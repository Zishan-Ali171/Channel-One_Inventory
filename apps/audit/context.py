"""Per-request context (IP address, browser) available to audit writes."""

from contextvars import ContextVar

_request_meta: ContextVar[dict | None] = ContextVar("audit_request_meta", default=None)


def client_ip(request) -> str | None:
    # Behind the production reverse proxy the real client address arrives in
    # X-Forwarded-For; only trust it when the proxy is configured to set it.
    from django.conf import settings

    if getattr(settings, "TRUST_X_FORWARDED_FOR", False):
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if forwarded:
            return forwarded.split(",")[0].strip() or None
    return request.META.get("REMOTE_ADDR") or None


def set_request(request):
    return _request_meta.set(
        {
            "ip": client_ip(request),
            "user_agent": request.META.get("HTTP_USER_AGENT", "")[:300],
        }
    )


def reset(token):
    _request_meta.reset(token)


def current() -> dict:
    return _request_meta.get() or {}
