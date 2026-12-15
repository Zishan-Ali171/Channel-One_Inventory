"""Per-request context (IP address, browser) available to audit writes."""

from contextvars import ContextVar

_request_meta: ContextVar[dict | None] = ContextVar("audit_request_meta", default=None)


def client_ip(request) -> str | None:
    """The user's address as written to the audit log.

    In production the app sits behind Caddy on the same server, so REMOTE_ADDR is
    the proxy (127.0.0.1) and the real address is the one the proxy appended to
    X-Forwarded-For. The header is believed only when TRUST_X_FORWARDED_FOR is on
    AND the request really came from a trusted proxy; then the right-most entry is
    used, because anything to its left was sent by the browser and can be faked.
    """
    from django.conf import settings

    remote = request.META.get("REMOTE_ADDR") or None
    if getattr(settings, "TRUST_X_FORWARDED_FOR", False) and remote in getattr(settings, "TRUSTED_PROXIES", ()):
        forwarded = [p.strip() for p in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if p.strip()]
        if forwarded:
            return forwarded[-1]
    return remote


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
