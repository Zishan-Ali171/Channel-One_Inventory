from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_POST

from apps.accounts.permissions import has_cap, require_cap
from apps.audit.services import record

from . import health
from .models import SystemCheck


@login_required
def dashboard(request):
    from apps.inventory.queries import dashboard_figures

    # FR-AUD-05: the Super Admin sees a failed or missed nightly check right away.
    alerts = health.alerts() if has_cap(request.user, "manage_settings") else []
    return render(request, "core/dashboard.html", {"fig": dashboard_figures(), "alerts": alerts})


@require_cap("manage_settings")
def system_health(request):
    from apps.accounts.models import User
    from apps.audit.models import AuditLog
    from apps.inventory.models import LedgerEntry, StockDocument

    checks = []
    for kind in SystemCheck.Kind:
        last = health.latest(kind)
        checks.append({"kind": kind, "last": last, "state": health.check_state(last)})
    try:
        from axes.models import AccessAttempt

        locked = AccessAttempt.objects.count()
    except Exception:  # axes tables missing: show unknown rather than fail the page
        locked = None
    return render(
        request,
        "core/health.html",
        {
            "facts": health.system_facts(),
            "checks": checks,
            "history": SystemCheck.objects.select_related("triggered_by")[:20],
            "counts": {
                "active_users": User.objects.filter(is_active=True).count(),
                "login_attempt_records": locked,
                "documents": StockDocument.objects.count(),
                "ledger_entries": LedgerEntry.objects.count(),
                "audit_entries": AuditLog.objects.count(),
            },
        },
    )


@require_cap("manage_settings")
@require_POST
def system_check_run(request, kind):
    runners = {"AUDIT_CHAIN": health.run_audit_chain_check, "RECONCILE": health.run_reconcile}
    if kind not in runners:
        messages.error(request, "Unknown check.")
        return redirect("core:health")
    check = runners[kind](request.user)
    (messages.success if check.ok else messages.error)(
        request, f"{check.get_kind_display()}: {'OK' if check.ok else 'FAILED'} – {check.message}"
    )
    return redirect("core:health")


@require_GET
def session_ping(request):
    """Lets the browser ask whether the session is still alive.

    Sent with the X-Session-Poll header so it does not count as activity.
    """
    return JsonResponse({"authenticated": request.user.is_authenticated})


def permission_denied(request, exception=None):
    user = getattr(request, "user", None)
    record(
        action="PERM_DENIED",
        module="core",
        user=user if user is not None and user.is_authenticated else None,
        object_type="url",
        object_repr=request.path[:200],
        success=False,
    )
    return render(
        request,
        "core/error.html",
        {"code": 403, "title": "Access denied", "message": "You do not have permission to open this page."},
        status=403,
    )


def page_not_found(request, exception=None):
    return render(
        request,
        "core/error.html",
        {"code": 404, "title": "Page not found", "message": "The page you asked for does not exist."},
        status=404,
    )


def server_error(request):
    return render(
        request,
        "core/error.html",
        {
            "code": 500,
            "title": "Something went wrong",
            "message": "The error has been logged. Please try again or contact the administrator.",
        },
        status=500,
    )
