from django.conf import settings

from apps.accounts.permissions import capabilities_for


def app_context(request):
    user = getattr(request, "user", None)
    caps = capabilities_for(user) if user is not None else set()
    return {
        "APP_TITLE": settings.APP_TITLE,
        "ORG_NAME": settings.ORG_NAME,
        "SESSION_IDLE_MINUTES": settings.SESSION_IDLE_MINUTES,
        "caps": caps,
        "approval_badge": _approval_badge(user) if "approve" in caps else 0,
    }


def _approval_badge(user):
    """Documents this approver can decide: waiting, and not created by them (BR-14)."""
    from apps.inventory.constants import DocStatus
    from apps.inventory.models import StockDocument

    return StockDocument.objects.filter(status=DocStatus.SUBMITTED).exclude(created_by=user).count()
