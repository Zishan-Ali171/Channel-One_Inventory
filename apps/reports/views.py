"""Report screens: index, generic report page (screen / print / Excel) and the memory card day sheet."""

from datetime import date, datetime

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from apps.accounts.permissions import has_cap, require_cap
from apps.audit.services import record
from apps.core.exports import xlsx_response
from apps.inventory.constants import IssueKind, Status
from apps.masterdata.models import Category, Department, Location, Person

from .registry import BY_CODE, REPORTS, memory_card_day

MAX_SCREEN_ROWS = 2000

INCIDENT_RESULTS = [
    (Status.MISSING, "Missing"),
    (Status.DAMAGED, "Damaged"),
    (Status.IN_HAND, "Recovered – In Hand"),
    (Status.WRITTEN_OFF, "Written off"),
]


def _date(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def _filters(report, get):
    """Parse the report's filters from the query string. Returns (params for the query, form state, summary)."""
    params, state, summary = {}, {}, []
    for name in report.filters:
        raw = get.get(name, "").strip()
        state[name] = raw
        if not raw:
            continue
        value = raw
        if name in ("date", "date_from", "date_to"):
            value = _date(raw)
        elif name == "at":
            try:
                value = timezone.make_aware(datetime.strptime(raw, "%Y-%m-%dT%H:%M"))
            except ValueError:
                value = None
        elif name == "category":
            value = Category.objects.filter(code=raw).first()
        elif name == "department":
            value = Department.objects.filter(pk=raw).first() if raw.isdigit() else None
        elif name == "district":
            value = Location.objects.filter(pk=raw).first() if raw.isdigit() else None
        elif name == "months":
            value = max(1, min(int(raw), 60)) if raw.isdigit() else None
        elif name == "status" and raw not in Status.values:
            value = None
        elif name == "issue_kind" and raw not in IssueKind.values:
            value = None
        if value is None:
            continue
        params[name] = value
        summary.append(f"{name.replace('_', ' ')}: {value}")
    return params, state, summary


def _columns(report, user):
    show_costs = has_cap(user, "view_costs")
    return [c for c in report.columns if show_costs or not c.cost]


def _cell(row, col):
    value = row.get(col.key)
    if isinstance(value, datetime):
        return timezone.localtime(value).replace(tzinfo=None) if timezone.is_aware(value) else value
    return value


def _choices():
    return {
        "categories": Category.objects.all(),
        "departments": Department.objects.filter(is_active=True),
        "districts": Location.objects.filter(type=Location.Type.DISTRICT, is_active=True).order_by("name"),
        "statuses": Status.choices,
        "issue_kinds": [(v, label.split(" (")[0]) for v, label in IssueKind.choices],
        "holder_types": Person.Type.choices,
        "incident_results": INCIDENT_RESULTS,
        "mnt_states": [("open", "Still away"), ("back", "Returned")],
    }


@require_cap("view_inventory")
def index(request):
    groups = {}
    for r in REPORTS:
        groups.setdefault(r.group, []).append(r)
    return render(request, "reports/index.html", {"groups": groups})


def _export(request, report, rows, cols, summary):
    if not has_cap(request.user, "export"):
        raise PermissionDenied("export")
    stamp = timezone.localtime()
    response = xlsx_response(
        f"{report.code}-{stamp:%Y%m%d-%H%M}.xlsx",
        report.code,
        [c.label for c in cols],
        (
            [_cell(r, c) if not r.get("is_group") else (r["is_group"] if i == 0 else "") for i, c in enumerate(cols)]
            for r in rows
        ),
        meta=[
            f"{settings.ORG_NAME} – {report.code} {report.title}",
            f"Exported {stamp:%d-%m-%Y %H:%M} by {request.user.username}",
            "Filter: " + ("; ".join(summary) or "none"),
        ],
    )
    record(
        action="EXPORT",
        module="reports",
        user=request.user,
        object_type="report",
        object_id=report.code,
        object_repr=report.title,
        after={"filter": summary, "rows": response.row_count},
    )
    return response


@require_cap("view_inventory")
def report(request, code):
    report = BY_CODE.get(code)
    if report is None:
        raise Http404
    want_xlsx = request.GET.get("format") == "xlsx"
    if report.url and not (want_xlsx and report.rows):
        args = ["people"] if report.url == "masterdata:list" else []
        target = reverse(report.url, args=args)
        query = request.GET.urlencode()
        return redirect(f"{target}?{query}" if query else target)
    params, state, summary = _filters(report, request.GET)
    if not request.GET and {"date_from", "date_to"} <= set(report.filters):
        # First visit: this month so far.
        today = timezone.localdate()
        params["date_from"], params["date_to"] = today.replace(day=1), today
        state["date_from"], state["date_to"] = params["date_from"].isoformat(), today.isoformat()
        summary = [f"date from: {params['date_from']}", f"date to: {today}"]
    rows = list(report.rows(params))
    cols = _columns(report, request.user)
    if want_xlsx:
        return _export(request, report, rows, cols, summary)
    return render(
        request,
        "reports/report.html",
        {
            "r": report,
            "cols": cols,
            "rows": [
                [(c, _cell(row, c), row) for c in cols] if not row.get("is_group") else row
                for row in rows[:MAX_SCREEN_ROWS]
            ],
            "raw_count": len(rows),
            "truncated": len(rows) > MAX_SCREEN_ROWS,
            "state": state,
            "summary": summary,
            "query": request.GET.urlencode(),
            "printed_at": timezone.localtime(),
            **_choices(),
        },
    )


@require_cap("view_inventory")
def memory_cards(request):
    """RPT-14: the SD Memory Card daily sheet, same layout as the Excel workbook."""
    day = _date(request.GET.get("date")) or timezone.localdate()
    if day > timezone.localdate():
        day = timezone.localdate()
    issues, summary, gross = memory_card_day(day)
    if request.GET.get("format") == "xlsx":
        if not has_cap(request.user, "export"):
            raise PermissionDenied("export")
        rows = [[i["reporter"], i["card"], i["qty"], i["date"], i["storage"], i["remarks"]] for i in issues]
        rows += [["", "Total", sum(i["qty"] for i in issues)], [], ["", "CARD SUMMARY"]]
        rows += [["", label, qty] for label, qty in summary] + [["", "GROSS TOTAL", gross]]
        response = xlsx_response(
            f"memory-cards-{day:%Y%m%d}.xlsx",
            f"{day:%d-%m-%Y}",
            ["REPORTER NAME", "CARD NO", "QTY", "ISSUE DATE", "STORAGE", "REMARKS"],
            rows,
            meta=[f"DAILY MEMORY CARD REPORT – {day:%d-%m-%Y}"],
        )
        record(
            action="EXPORT",
            module="reports",
            user=request.user,
            object_type="report",
            object_id="RPT-14",
            object_repr="Daily Memory Card report",
            after={"date": day.isoformat(), "rows": len(issues)},
        )
        return response
    return render(
        request,
        "reports/memory_cards.html",
        {
            "day": day,
            "issues": issues,
            "summary": summary,
            "gross": gross,
            "total": sum(i["qty"] for i in issues),
            "printed_at": timezone.localtime(),
            "today": date.today().isoformat(),
        },
    )
