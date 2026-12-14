from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from apps.audit.services import record


@login_required
def dashboard(request):
    from apps.inventory.queries import dashboard_figures

    return render(request, "core/dashboard.html", {"fig": dashboard_figures()})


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
