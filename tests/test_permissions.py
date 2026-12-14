"""T-PERM: every protected URL x every role, checked on the server."""

import pytest
from django.urls import reverse

from apps.accounts.models import Role
from apps.accounts.permissions import has_cap
from apps.audit.models import AuditLog
from apps.audit.services import record

SUPER, MANAGER, MGMT = Role.SUPER_ADMIN, Role.STORE_MANAGER, Role.MANAGEMENT


def admin_only_get_urls(target_pk):
    return [
        reverse("accounts:user_list"),
        reverse("accounts:user_create"),
        reverse("accounts:user_edit", args=[target_pk]),
        reverse("accounts:user_set_password", args=[target_pk]),
    ]


@pytest.mark.parametrize("role, expected", [(SUPER, 200), (MANAGER, 403), (MGMT, 403)])
def test_user_admin_pages(client, make_user, role, expected):
    target = make_user(username="target")
    client.force_login(make_user(role))
    for url in admin_only_get_urls(target.pk):
        assert client.get(url).status_code == expected, url


@pytest.mark.parametrize("role", [MANAGER, MGMT])
def test_non_admin_cannot_post_user_changes_by_crafted_request(client, make_user, role):
    target = make_user(username="target")
    client.force_login(make_user(role))
    r1 = client.post(
        reverse("accounts:user_create"),
        {
            "username": "hacker",
            "full_name": "X",
            "role": SUPER,
            "password1": "Very-Strong-123",
            "password2": "Very-Strong-123",
        },
    )
    r2 = client.post(reverse("accounts:user_toggle_active", args=[target.pk]), {"reason": "x"})
    r3 = client.post(
        reverse("accounts:user_edit", args=[target.pk]), {"username": "target", "full_name": "T", "role": SUPER}
    )
    assert (r1.status_code, r2.status_code, r3.status_code) == (403, 403, 403)
    target.refresh_from_db()
    assert target.role == MANAGER and target.is_active
    assert AuditLog.objects.filter(action="PERM_DENIED", success=False).count() >= 3


@pytest.mark.parametrize("role", [SUPER, MANAGER, MGMT])
def test_everyone_signed_in_reaches_dashboard_and_audit(client, make_user, role):
    client.force_login(make_user(role))
    assert client.get(reverse("core:dashboard")).status_code == 200
    assert client.get(reverse("audit:list")).status_code == 200


def test_anonymous_redirected_from_every_page(client, make_user):
    target = make_user(username="target")
    for url in [reverse("core:dashboard"), reverse("audit:list"), *admin_only_get_urls(target.pk)]:
        resp = client.get(url)
        assert resp.status_code == 302 and "/accounts/login/" in resp.url, url


def test_manager_sees_only_own_audit_entries(client, make_user):
    me, other = make_user(username="me"), make_user(username="other")
    record(action="TEST_MINE", module="t", user=me)
    record(action="TEST_OTHER", module="t", user=other)
    client.force_login(me)
    body = client.get(reverse("audit:list")).content
    assert b"TEST_MINE" in body and b"TEST_OTHER" not in body


def test_auditor_sees_all_audit_entries(client, make_user):
    a, b = make_user(username="a"), make_user(username="b")
    record(action="TEST_A", module="t", user=a)
    record(action="TEST_B", module="t", user=b)
    client.force_login(make_user(MGMT))
    body = client.get(reverse("audit:list")).content
    assert b"TEST_A" in body and b"TEST_B" in body


@pytest.mark.parametrize(
    "role, flags, cap, expected",
    [
        (MGMT, {"perm_approver": True}, "approve", True),
        (MGMT, {}, "approve", False),
        (MANAGER, {"perm_approver": True}, "approve", False),  # flag ignored for wrong role
        (SUPER, {}, "approve", True),
        (MANAGER, {}, "operate_inventory", True),
        (MGMT, {}, "operate_inventory", False),  # read-only role
        (MGMT, {}, "view_audit_all", True),
        (MANAGER, {}, "view_audit_all", False),
        (MANAGER, {"perm_import": True}, "import", True),
        (MGMT, {"perm_import": True}, "import", False),
        (MANAGER, {}, "view_costs", False),
        (MANAGER, {"perm_view_costs": True}, "view_costs", True),
    ],
)
def test_capability_rules(make_user, role, flags, cap, expected):
    assert has_cap(make_user(role, **flags), cap) is expected


def test_deactivated_user_has_no_capabilities(make_user):
    user = make_user(SUPER, is_active=False)
    assert not has_cap(user, "manage_users")


def test_unknown_capability_is_a_programming_error(make_user):
    with pytest.raises(ValueError):
        has_cap(make_user(), "launch_rockets")
