from django.conf import settings

from apps.accounts.permissions import capabilities_for


def app_context(request):
    user = getattr(request, "user", None)
    return {
        "APP_TITLE": settings.APP_TITLE,
        "ORG_NAME": settings.ORG_NAME,
        "SESSION_IDLE_MINUTES": settings.SESSION_IDLE_MINUTES,
        "caps": capabilities_for(user) if user is not None else set(),
    }
