"""Audit every sign-in event (FR-AUTH-07)."""

import time

from axes.signals import user_locked_out
from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver

from apps.audit.services import record
from apps.core.middleware import SESSION_LAST_ACTIVITY, SESSION_LOGIN_AT


@receiver(user_logged_in)
def on_login(sender, request, user, **kwargs):
    now = time.time()
    request.session[SESSION_LOGIN_AT] = now
    request.session[SESSION_LAST_ACTIVITY] = now
    record(
        action="LOGIN_OK",
        module="accounts",
        user=user,
        object_type="user",
        object_id=user.pk,
        object_repr=user.username,
    )


@receiver(user_logged_out)
def on_logout(sender, request, user, **kwargs):
    if user is not None:
        record(
            action="LOGOUT",
            module="accounts",
            user=user,
            object_type="user",
            object_id=user.pk,
            object_repr=user.username,
        )


@receiver(user_login_failed)
def on_login_failed(sender, credentials, request=None, **kwargs):
    username = (credentials or {}).get("username", "")
    record(
        action="LOGIN_FAIL",
        module="accounts",
        username=str(username)[:150],
        object_type="user",
        object_repr=str(username)[:200],
        success=False,
    )


@receiver(user_locked_out)
def on_locked_out(sender, request, username, ip_address, **kwargs):
    record(
        action="LOGIN_LOCKED",
        module="accounts",
        username=str(username or "")[:150],
        object_type="user",
        object_repr=str(username or "")[:200],
        success=False,
    )
