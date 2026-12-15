"""Read-only audit screens (FR-AUD-04): search, entry detail, Excel export, user activity (RPT-15).

There is deliberately no create/edit/delete view: entries are written only by
`services.record`, and the database refuses changes (FR-AUD-03).
"""

from datetime import datetime, time, timedelta

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Max, Min, Q
from django.shortcuts import get_object_or_404, render
from django.utils import timezone

from apps.accounts.permissions import has_cap, require_cap
from apps.core.exports import xlsx_response

from .models import AuditLog
from .services import record

DAYS = {"MON": 1, "TUE": 2, "WED": 3, "THU": 4, "FRI": 5, "SAT": 6, "SUN": 7}
LOGIN_FAILURES = ("LOGIN_FAIL", "LOGIN_LOCKED")


def _parse_date(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def _parse_time(value, default):
    for candidate in (value, default):
        try:
            return datetime.strptime(candidate, "%H:%M").time()
        except (TypeError, ValueError):
            continue
    return time(9, 0)


def after_hours_q(start: time, end: time) -> Q:
    """Entries before `start`, at/after `end` (Dhaka time), or on a configured day off."""
    q = Q(occurred_at__time__lt=start) | Q(occurred_at__time__gte=end)
    days_off = [DAYS[d.strip().upper()[:3]] for d in settings.OFFICE_DAYS_OFF if d.strip().upper()[:3] in DAYS]
    if days_off:
        q |= Q(occurred_at__iso_week_day__in=days_off)
    return q


def _visible(user):
    qs = AuditLog.objects.all()
    # Store Managers see only their own actions; Super Admin and Management see all.
    if not has_cap(user, "view_audit_all"):
        qs = qs.filter(user=user)
    return qs


def _search(request):
    """Apply the search filters. Returns (queryset, filters for the form, human-readable summary)."""
    g = request.GET
    own_only = not has_cap(request.user, "view_audit_all")
    qs = _visible(request.user)
    f = {
        "user": "" if own_only else g.get("user", "").strip(),
        "module": g.get("module", "").strip(),
        "action": g.get("action", "").strip(),
        "record": g.get("record", "").strip(),
        "ip": g.get("ip", "").strip(),
        "from": g.get("from", ""),
        "to": g.get("to", ""),
        "outcome": g.get("outcome", ""),
        "after_hours": g.get("after_hours") == "1",
        "start": g.get("start") or settings.OFFICE_HOURS_START,
        "end": g.get("end") or settings.OFFICE_HOURS_END,
    }
    summary = []
    if f["user"]:
        qs = qs.filter(username__icontains=f["user"])
        summary.append(f"user contains '{f['user']}'")
    if f["module"]:
        qs = qs.filter(module=f["module"])
        summary.append(f"module {f['module']}")
    if f["action"]:
        qs = qs.filter(action__icontains=f["action"])
        summary.append(f"action contains '{f['action']}'")
    if f["record"]:
        rec = f["record"]
        qs = qs.filter(Q(object_repr__icontains=rec) | Q(object_id=rec) | Q(object_type__iexact=rec))
        summary.append(f"record '{rec}'")
    if f["ip"]:
        qs = qs.filter(ip__startswith=f["ip"]) if f["ip"].replace(".", "").isdigit() else qs.filter(ip=f["ip"])
        summary.append(f"IP {f['ip']}")
    tz = timezone.get_current_timezone()
    d_from, d_to = _parse_date(f["from"]), _parse_date(f["to"])
    if d_from:
        qs = qs.filter(occurred_at__gte=datetime.combine(d_from, time.min, tz))
        summary.append(f"from {d_from:%d-%m-%Y}")
    if d_to:
        qs = qs.filter(occurred_at__lte=datetime.combine(d_to, time.max, tz))
        summary.append(f"to {d_to:%d-%m-%Y}")
    if f["outcome"] == "failed":
        qs = qs.filter(success=False)
        summary.append("failed/refused only")
    if f["after_hours"]:
        start = _parse_time(f["start"], settings.OFFICE_HOURS_START)
        end = _parse_time(f["end"], settings.OFFICE_HOURS_END)
        f["start"], f["end"] = start.strftime("%H:%M"), end.strftime("%H:%M")
        qs = qs.filter(after_hours_q(start, end))
        summary.append(f"after hours (before {f['start']} or from {f['end']})")
    if own_only:
        summary.append("own actions only")
    return qs, f, summary


@login_required
def audit_list(request):
    qs, filters, summary = _search(request)
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    visible = _visible(request.user)
    return render(
        request,
        "audit/list.html",
        {
            "page": page,
            "filters": filters,
            "summary": summary,
            "own_only": not has_cap(request.user, "view_audit_all"),
            "modules": visible.order_by().values_list("module", flat=True).distinct().order_by("module"),
            "can_export": has_cap(request.user, "export"),
            "query": request.GET.urlencode(),
        },
    )


@login_required
def audit_entry(request, pk):
    entry = get_object_or_404(_visible(request.user), pk=pk)
    return render(request, "audit/entry.html", {"e": entry})


@require_cap("export")
def audit_export(request):
    qs, _filters, summary = _search(request)
    stamp = timezone.localtime()
    rows = (
        (
            e.id,
            e.occurred_at,
            e.username,
            e.role,
            e.module,
            e.action,
            e.object_type,
            e.object_id,
            e.object_repr,
            e.before,
            e.after,
            e.reason,
            "Yes" if e.success else "No",
            e.ip,
            e.user_agent,
        )
        for e in qs.iterator(chunk_size=2000)
    )
    response = xlsx_response(
        f"audit-log-{stamp:%Y%m%d-%H%M}.xlsx",
        "Audit log",
        [
            "#",
            "Time (Dhaka)",
            "User",
            "Role",
            "Module",
            "Action",
            "Record type",
            "Record ID",
            "Record",
            "Before",
            "After",
            "Reason",
            "Success",
            "IP",
            "Browser",
        ],
        rows,
        meta=[
            f"{settings.ORG_NAME} - audit log export",
            f"Exported {stamp:%d-%m-%Y %H:%M} by {request.user.username}",
            "Filter: " + ("; ".join(summary) or "none"),
        ],
    )
    record(
        action="EXPORT",
        module="audit",
        user=request.user,
        object_type="audit_log",
        after={"filter": summary, "rows": response.row_count},
    )
    return response


def _activity(start_date, end_date, office_start, office_end):
    tz = timezone.get_current_timezone()
    qs = AuditLog.objects.filter(
        occurred_at__gte=datetime.combine(start_date, time.min, tz),
        occurred_at__lte=datetime.combine(end_date, time.max, tz),
    ).exclude(username="")
    return (
        qs.values("username")
        .annotate(
            total=Count("id"),
            logins=Count("id", filter=Q(action="LOGIN_OK")),
            failed_logins=Count("id", filter=Q(action__in=LOGIN_FAILURES)),
            denied=Count("id", filter=Q(action="PERM_DENIED")),
            posted=Count("id", filter=Q(action="DOC_POST", success=True)),
            after_hours=Count("id", filter=after_hours_q(office_start, office_end)),
            first=Min("occurred_at"),
            last=Max("occurred_at"),
        )
        .order_by("username")
    )


@require_cap("view_audit_all")
def user_activity(request):
    """RPT-15: who did how much, when, and how much of it after hours."""
    today = timezone.localdate()
    start_date = _parse_date(request.GET.get("from")) or today - timedelta(days=29)
    end_date = _parse_date(request.GET.get("to")) or today
    if end_date < start_date:
        start_date, end_date = end_date, start_date
    office_start = _parse_time(request.GET.get("start"), settings.OFFICE_HOURS_START)
    office_end = _parse_time(request.GET.get("end"), settings.OFFICE_HOURS_END)
    rows = list(_activity(start_date, end_date, office_start, office_end))
    if request.GET.get("format") == "xlsx":
        if not has_cap(request.user, "export"):
            raise PermissionDenied("export")
        period = f"{start_date:%d-%m-%Y} to {end_date:%d-%m-%Y}"
        response = xlsx_response(
            f"user-activity-{start_date:%Y%m%d}-{end_date:%Y%m%d}.xlsx",
            "User activity",
            [
                "User",
                "Actions",
                "Sign-ins",
                "Failed sign-ins",
                "Access refused",
                "Documents posted",
                "After-hours actions",
                "First activity",
                "Last activity",
            ],
            (
                [
                    r["username"],
                    r["total"],
                    r["logins"],
                    r["failed_logins"],
                    r["denied"],
                    r["posted"],
                    r["after_hours"],
                    r["first"],
                    r["last"],
                ]
                for r in rows
            ),
            meta=[
                f"{settings.ORG_NAME} - user activity",
                f"Period {period}",
                f"After hours = before {office_start:%H:%M} or from {office_end:%H:%M}",
            ],
        )
        record(
            action="EXPORT",
            module="audit",
            user=request.user,
            object_type="user_activity",
            after={"period": period, "rows": response.row_count},
        )
        return response
    return render(
        request,
        "audit/activity.html",
        {
            "rows": rows,
            "from": start_date.isoformat(),
            "to": end_date.isoformat(),
            "start": office_start.strftime("%H:%M"),
            "end": office_end.strftime("%H:%M"),
            "days_off": settings.OFFICE_DAYS_OFF,
            "query": request.GET.urlencode(),
        },
    )
