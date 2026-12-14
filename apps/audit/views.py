"""Read-only audit log. The full search screen (filters, export) is Phase 5."""

from datetime import datetime, time

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import render
from django.utils import timezone

from apps.accounts.permissions import has_cap

from .models import AuditLog


def _parse_date(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


@login_required
def audit_list(request):
    qs = AuditLog.objects.all()
    # Store Managers see only their own actions; Super Admin and Management see all.
    if not has_cap(request.user, "view_audit_all"):
        qs = qs.filter(user=request.user)

    q_user = request.GET.get("user", "").strip()
    q_action = request.GET.get("action", "").strip()
    d_from = _parse_date(request.GET.get("from"))
    d_to = _parse_date(request.GET.get("to"))
    if q_user:
        qs = qs.filter(username__icontains=q_user)
    if q_action:
        qs = qs.filter(action__icontains=q_action)
    tz = timezone.get_current_timezone()
    if d_from:
        qs = qs.filter(occurred_at__gte=datetime.combine(d_from, time.min, tz))
    if d_to:
        qs = qs.filter(occurred_at__lte=datetime.combine(d_to, time.max, tz))

    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(
        request,
        "audit/list.html",
        {
            "page": page,
            "filters": {
                "user": q_user,
                "action": q_action,
                "from": request.GET.get("from", ""),
                "to": request.GET.get("to", ""),
            },
            "own_only": not has_cap(request.user, "view_audit_all"),
        },
    )
