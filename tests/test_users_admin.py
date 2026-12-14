"""User administration by the Super Administrator."""

from django.urls import reverse

from apps.accounts.models import Role, User
from apps.audit.models import AuditLog

NEW_PW = "Temp-Password-2026"


def create_payload(**over):
    data = {
        "username": "Store.Staff1",
        "full_name": "Store Staff One",
        "email": "",
        "role": Role.STORE_MANAGER,
        "password1": NEW_PW,
        "password2": NEW_PW,
    }
    data.update(over)
    return data


def test_create_user(client, superadmin):
    client.force_login(superadmin)
    resp = client.post(reverse("accounts:user_create"), create_payload())
    assert resp.status_code == 302
    user = User.objects.get(username="store.staff1")  # stored lower-case
    assert user.must_change_password and user.check_password(NEW_PW)
    assert not user.is_staff and not user.is_superuser
    entry = AuditLog.objects.get(action="USER_CREATE", object_id=str(user.pk))
    assert entry.user == superadmin and entry.after["role"] == Role.STORE_MANAGER
    assert "password" not in entry.after


def test_duplicate_username_case_insensitive(client, superadmin, make_user):
    make_user(username="store.staff1")
    client.force_login(superadmin)
    resp = client.post(reverse("accounts:user_create"), create_payload(username="STORE.STAFF1"))
    assert resp.status_code == 200 and b"already taken" in resp.content


def test_weak_initial_password_rejected(client, superadmin):
    client.force_login(superadmin)
    resp = client.post(reverse("accounts:user_create"), create_payload(password1="12345", password2="12345"))
    assert resp.status_code == 200
    assert not User.objects.filter(username="store.staff1").exists()


def test_flag_not_allowed_for_role(client, superadmin):
    client.force_login(superadmin)
    resp = client.post(reverse("accounts:user_create"), create_payload(perm_approver="on"))
    assert resp.status_code == 200 and b"Not available for the role" in resp.content


def test_management_can_be_made_approver(client, superadmin):
    client.force_login(superadmin)
    client.post(
        reverse("accounts:user_create"), create_payload(username="agm", role=Role.MANAGEMENT, perm_approver="on")
    )
    assert User.objects.get(username="agm").perm_approver


def test_edit_records_only_changed_fields(client, superadmin, make_user):
    target = make_user(username="target")
    client.force_login(superadmin)
    client.post(
        reverse("accounts:user_edit", args=[target.pk]),
        {"username": "target", "full_name": "Renamed Person", "email": "", "role": Role.STORE_MANAGER},
    )
    entry = AuditLog.objects.get(action="USER_UPDATE")
    assert entry.before == {"full_name": target.full_name}
    assert entry.after == {"full_name": "Renamed Person"}


def test_deactivate_requires_reason_and_blocks_login(client, superadmin, make_user):
    target = make_user(username="target")
    client.force_login(superadmin)
    client.post(reverse("accounts:user_toggle_active", args=[target.pk]), {"reason": ""})
    target.refresh_from_db()
    assert target.is_active
    client.post(reverse("accounts:user_toggle_active", args=[target.pk]), {"reason": "Resigned"})
    target.refresh_from_db()
    assert not target.is_active
    assert AuditLog.objects.get(action="USER_DEACTIVATE").reason == "Resigned"


def test_cannot_deactivate_self(client, superadmin):
    client.force_login(superadmin)
    client.post(reverse("accounts:user_toggle_active", args=[superadmin.pk]), {"reason": "oops"})
    superadmin.refresh_from_db()
    assert superadmin.is_active


def test_cannot_demote_own_super_admin_role(client, superadmin):
    client.force_login(superadmin)
    resp = client.post(
        reverse("accounts:user_edit", args=[superadmin.pk]),
        {"username": "admin1", "full_name": "A", "email": "", "role": Role.STORE_MANAGER},
    )
    assert resp.status_code == 200
    superadmin.refresh_from_db()
    assert superadmin.role == Role.SUPER_ADMIN


def test_last_super_admin_cannot_be_demoted(client, superadmin, make_user):
    other_admin = make_user(Role.SUPER_ADMIN, username="admin2")
    client.force_login(other_admin)
    # Deactivate admin2's colleague so admin2 is the only active one... then try to demote admin1 (inactive)
    superadmin.is_active = False
    superadmin.save()
    resp = client.post(
        reverse("accounts:user_edit", args=[other_admin.pk]),
        {"username": "admin2", "full_name": "B", "email": "", "role": Role.MANAGEMENT},
    )
    assert resp.status_code == 200
    other_admin.refresh_from_db()
    assert other_admin.role == Role.SUPER_ADMIN


def test_admin_sets_temporary_password(client, superadmin, make_user):
    target = make_user(username="target")
    client.force_login(superadmin)
    client.post(reverse("accounts:user_set_password", args=[target.pk]), {"password1": NEW_PW, "password2": NEW_PW})
    target.refresh_from_db()
    assert target.check_password(NEW_PW) and target.must_change_password
    assert AuditLog.objects.filter(action="USER_PASSWORD_RESET", object_id=str(target.pk)).exists()
