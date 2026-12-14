"""T-AUTH: sign-in, lockout, forced password change, session limits."""

import time

import pytest
from django.urls import reverse

from apps.audit.models import AuditLog
from apps.core.middleware import SESSION_LAST_ACTIVITY, SESSION_LOGIN_AT

from .conftest import PASSWORD

LOGIN = reverse("accounts:login")
DASH = reverse("core:dashboard")


def post_login(client, username, password):
    return client.post(LOGIN, {"username": username, "password": password})


def test_login_success_redirects_and_is_audited(client, manager):
    resp = post_login(client, "manager1", PASSWORD)
    assert resp.status_code == 302 and resp.url == DASH
    assert AuditLog.objects.filter(action="LOGIN_OK", user=manager).exists()


def test_username_is_case_insensitive(client, manager):
    resp = post_login(client, "MANAGER1", PASSWORD)
    assert resp.status_code == 302


def test_wrong_password_is_refused_and_audited(client, manager):
    resp = post_login(client, "manager1", "wrong-password")
    assert resp.status_code == 200
    assert b"Incorrect username or password" in resp.content
    assert AuditLog.objects.filter(action="LOGIN_FAIL", username="manager1", success=False).exists()
    assert "_auth_user_id" not in client.session


def test_lockout_after_five_failures_even_with_correct_password(client, manager, settings):
    for _ in range(settings.AXES_FAILURE_LIMIT):
        post_login(client, "manager1", "wrong-password")
    resp = post_login(client, "manager1", PASSWORD)
    assert resp.status_code == 429
    assert b"temporarily locked" in resp.content
    assert "_auth_user_id" not in client.session
    assert AuditLog.objects.filter(action="LOGIN_LOCKED").exists()


def test_lockout_is_per_username_not_per_office_ip(client, manager, make_user, settings):
    make_user(username="colleague")
    for _ in range(settings.AXES_FAILURE_LIMIT):
        post_login(client, "manager1", "wrong-password")
    # Same IP address, different person: must still be able to sign in.
    assert post_login(client, "colleague", PASSWORD).status_code == 302


def test_inactive_user_cannot_login(client, make_user):
    make_user(username="gone", is_active=False)
    resp = post_login(client, "gone", PASSWORD)
    assert resp.status_code == 200
    assert "_auth_user_id" not in client.session


def test_session_key_rotates_on_login(client, manager):
    client.get(LOGIN)
    before = client.session.session_key
    post_login(client, "manager1", PASSWORD)
    assert client.session.session_key != before


def test_logout_requires_post(client_for, manager):
    c = client_for(manager)
    assert c.get(reverse("accounts:logout")).status_code == 405
    resp = c.post(reverse("accounts:logout"))
    assert resp.status_code == 302
    assert AuditLog.objects.filter(action="LOGOUT", user=manager).exists()


def test_anonymous_is_redirected_to_login(client, db):
    resp = client.get(DASH)
    assert resp.status_code == 302 and resp.url.startswith(LOGIN)


# --- forced password change -------------------------------------------------


def test_must_change_password_blocks_other_pages(client_for, make_user):
    user = make_user(username="newbie", must_change_password=True)
    c = client_for(user)
    resp = c.get(DASH)
    assert resp.status_code == 302 and resp.url == reverse("accounts:password_change")
    assert c.get(reverse("audit:list")).status_code == 302


def test_password_change_clears_flag_and_is_audited(client_for, make_user):
    user = make_user(username="newbie", must_change_password=True)
    c = client_for(user)
    resp = c.post(
        reverse("accounts:password_change"),
        {
            "old_password": PASSWORD,
            "new_password1": "Another-Strong-77",
            "new_password2": "Another-Strong-77",
        },
    )
    assert resp.status_code == 302
    user.refresh_from_db()
    assert not user.must_change_password and user.password_changed_at is not None
    assert user.check_password("Another-Strong-77")
    assert c.get(DASH).status_code == 200  # still signed in
    assert AuditLog.objects.filter(action="PASSWORD_CHANGE", user=user).exists()


@pytest.mark.parametrize("new", ["short1", "password123", "12345678901", "Correct-Horse-42!"])
def test_weak_or_unchanged_passwords_rejected(client_for, make_user, new):
    user = make_user(must_change_password=True)
    c = client_for(user)
    resp = c.post(
        reverse("accounts:password_change"), {"old_password": PASSWORD, "new_password1": new, "new_password2": new}
    )
    assert resp.status_code == 200
    user.refresh_from_db()
    assert user.must_change_password and user.check_password(PASSWORD)


# --- session limits -----------------------------------------------------------


def _age_session(c, key, seconds):
    s = c.session
    s[key] = time.time() - seconds
    s.save()


def test_idle_timeout_logs_out(client_for, manager, settings):
    c = client_for(manager)
    assert c.get(DASH).status_code == 200
    _age_session(c, SESSION_LAST_ACTIVITY, settings.SESSION_IDLE_MINUTES * 60 + 5)
    resp = c.get(DASH)
    assert resp.status_code == 302 and resp.url.startswith(LOGIN)
    assert "_auth_user_id" not in c.session
    assert AuditLog.objects.filter(action="SESSION_EXPIRED", after__reason="idle").exists()


def test_absolute_timeout_logs_out_even_when_active(client_for, manager, settings):
    c = client_for(manager)
    c.get(DASH)
    _age_session(c, SESSION_LOGIN_AT, settings.SESSION_ABSOLUTE_HOURS * 3600 + 5)
    resp = c.get(DASH)
    assert resp.status_code == 302
    assert AuditLog.objects.filter(action="SESSION_EXPIRED", after__reason="absolute").exists()


def test_session_poll_does_not_count_as_activity(client_for, manager):
    c = client_for(manager)
    c.get(DASH)
    _age_session(c, SESSION_LAST_ACTIVITY, 60)
    before = c.session[SESSION_LAST_ACTIVITY]
    c.get(reverse("core:session_ping"), headers={"X-Session-Poll": "1"})
    assert c.session[SESSION_LAST_ACTIVITY] == before
