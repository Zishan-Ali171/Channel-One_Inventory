"""Session timeout and forced password change, enforced on every request."""

import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.urls import reverse

from apps.audit.services import record

SESSION_LOGIN_AT = "_login_at"
SESSION_LAST_ACTIVITY = "_last_activity"


class SessionTimeoutMiddleware:
    """Log the user out after an idle period or an absolute session length.

    Both limits come from settings (SESSION_IDLE_MINUTES, SESSION_ABSOLUTE_HOURS)
    and are checked on the server, so they cannot be bypassed in the browser.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            now = time.time()
            login_at = request.session.get(SESSION_LOGIN_AT)
            last = request.session.get(SESSION_LAST_ACTIVITY)
            idle_limit = settings.SESSION_IDLE_MINUTES * 60
            absolute_limit = settings.SESSION_ABSOLUTE_HOURS * 3600
            reason = None
            if login_at is None:
                # Session from before this middleware existed: start the clocks.
                request.session[SESSION_LOGIN_AT] = now
            elif now - login_at > absolute_limit:
                reason = "absolute"
            elif last is not None and now - last > idle_limit:
                reason = "idle"
            if reason:
                record(
                    action="SESSION_EXPIRED",
                    module="accounts",
                    user=user,
                    object_type="user",
                    object_id=user.pk,
                    object_repr=user.username,
                    after={"reason": reason},
                )
                logout(request)
                messages.info(
                    request,
                    "Your session ended because it was inactive for too long."
                    if reason == "idle"
                    else "Your session reached its maximum length. Please sign in again.",
                )
                return redirect(settings.LOGIN_URL)
            # Background keep-alive polls must not count as activity.
            if request.headers.get("X-Session-Poll") != "1":
                request.session[SESSION_LAST_ACTIVITY] = now
        return self.get_response(request)


class SecurityHeadersMiddleware:
    """Headers Django does not add by itself.

    - Permissions-Policy: switch off browser features the app never uses.
    - Cache-Control: pages shown to a signed-in user hold staff and stock data,
      so the browser must not keep them (shared store PCs, the Back button after
      sign-out). Static files are not affected.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers.setdefault("Permissions-Policy", settings.PERMISSIONS_POLICY)
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and "Cache-Control" not in response.headers:
            response.headers["Cache-Control"] = "no-store, private"
        return response


class ForcePasswordChangeMiddleware:
    """Users flagged `must_change_password` can only reach the change form."""

    ALLOWED_URL_NAMES = ("accounts:password_change", "accounts:logout")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and user.must_change_password:
            allowed = {reverse(name) for name in self.ALLOWED_URL_NAMES}
            static_prefix = "/" + settings.STATIC_URL.lstrip("/")
            if request.path not in allowed and not request.path.startswith(static_prefix):
                return redirect("accounts:password_change")
        return self.get_response(request)
