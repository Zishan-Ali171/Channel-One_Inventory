"""Phase 5: approval rules (T-APR), audit search/export/activity (T-AUD), health checks, security headers."""

from datetime import datetime, time, timedelta
from io import BytesIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from apps.accounts.models import Role
from apps.approvals.models import ApprovalSwitch
from apps.audit.models import AuditLog
from apps.audit.services import record
from apps.core import health
from apps.core.exports import xlsx_response
from apps.core.models import SystemCheck
from apps.inventory import posting
from apps.inventory.constants import DocStatus
from apps.inventory.posting import PostingError

from .inventory_helpers import issue, make_item, make_person, receive

pytestmark = pytest.mark.django_db


@pytest.fixture
def no_backup_alerts(monkeypatch):
    """These tests look at the nightly checks only; backup alerts have their own tests."""
    monkeypatch.setattr("apps.backups.services.alerts", lambda: [])


# --- Approval rules ---------------------------------------------------------------


def test_switch_change_needs_reason_and_is_audited(client, superadmin):
    client.force_login(superadmin)
    url = reverse("approvals:switch_set")
    client.post(url, {"doc_type": "ISS", "requires_approval": "1", "reason": ""})
    assert not ApprovalSwitch.required("ISS")
    client.post(url, {"doc_type": "ISS", "requires_approval": "1", "reason": "AGM wants to see all issues"})
    assert ApprovalSwitch.required("ISS")
    entry = AuditLog.objects.get(action="APPROVAL_SWITCH")
    assert entry.before == {"requires_approval": False} and entry.after == {"requires_approval": True}
    assert entry.reason == "AGM wants to see all issues" and entry.user == superadmin


def test_switch_on_blocks_direct_posting(manager, superadmin):
    item, person = make_item(), make_person()
    receive(manager, item, n=2)
    ApprovalSwitch.objects.update_or_create(doc_type="ISS", defaults={"requires_approval": True})
    doc = issue(manager, item, person)
    with pytest.raises(PostingError):
        posting.post(doc.pk, manager)
    doc.refresh_from_db()
    assert doc.status == DocStatus.DRAFT


def test_management_cannot_change_switches_by_crafted_post(client, make_user):
    client.force_login(make_user(Role.MANAGEMENT, perm_approver=True))
    r = client.post(reverse("approvals:switch_set"), {"doc_type": "WOF", "requires_approval": "0", "reason": "x"})
    assert r.status_code == 403
    assert ApprovalSwitch.required("WOF")


def test_approval_badge_counts_only_others_documents(client, manager, make_user, superadmin):
    from apps.approvals import services as approvals
    from apps.inventory import documents
    from apps.inventory.constants import DocType

    item = make_item()
    receive(manager, item, n=3)
    agm = make_user(Role.MANAGEMENT, perm_approver=True)
    for author in (manager, superadmin):
        adj = documents.create_draft(DocType.ADJ, author, reason_code="COUNT", reason_text="count")
        documents.add_line(adj, author, item=item, source="", to_status="STOCK", qty=1)
        approvals.submit(adj, author)
    client.force_login(agm)
    assert client.get(reverse("core:dashboard")).context["approval_badge"] == 2
    client.force_login(superadmin)  # cannot decide their own
    assert client.get(reverse("core:dashboard")).context["approval_badge"] == 1
    client.force_login(manager)
    assert client.get(reverse("core:dashboard")).context["approval_badge"] == 0


# --- Audit search -----------------------------------------------------------------


def _at(hour, minute=0, days_ago=1):
    day = timezone.localdate() - timedelta(days=days_ago)
    return datetime.combine(day, time(hour, minute), timezone.get_current_timezone())


def _entry_at(user, when, action="TEST_EVENT", **kw):
    """Audit rows are append-only, so tests set the time through the record() clock."""
    from unittest import mock

    with mock.patch("apps.audit.services.timezone.now", return_value=when):
        return record(action=action, module=kw.pop("module", "test"), user=user, **kw)


def test_after_hours_filter_uses_dhaka_time(client, superadmin, manager):
    early, office, late = _at(7, 30), _at(11), _at(22, 15)
    for when in (early, office, late):
        _entry_at(manager, when)
    client.force_login(superadmin)
    page = client.get(reverse("audit:list"), {"action": "TEST_EVENT", "after_hours": "1"}).context["page"]
    times = sorted(timezone.localtime(e.occurred_at).hour for e in page)
    assert times == [7, 22]
    page = client.get(
        reverse("audit:list"), {"action": "TEST_EVENT", "after_hours": "1", "start": "06:00", "end": "23:00"}
    ).context["page"]
    assert len(page) == 0


def test_days_off_count_as_after_hours(client, superadmin, manager, settings):
    office = _at(11, days_ago=1)
    settings.OFFICE_DAYS_OFF = [office.strftime("%a").upper()]
    _entry_at(manager, office)
    client.force_login(superadmin)
    page = client.get(reverse("audit:list"), {"action": "TEST_EVENT", "after_hours": "1"}).context["page"]
    assert len(page) == 1


def test_search_by_module_record_ip_and_outcome(client, superadmin, manager):
    from django.test import RequestFactory

    from apps.audit import context

    token = context.set_request(RequestFactory().get("/", REMOTE_ADDR="192.168.10.25"))
    try:
        record(
            action="DOC_POST",
            module="inventory",
            user=manager,
            object_type="stock_document",
            object_id="77",
            object_repr="ISS-2026-000077",
        )
    finally:
        context.reset(token)
    record(action="PERM_DENIED", module="core", user=manager, success=False)
    client.force_login(superadmin)
    get = lambda **q: list(client.get(reverse("audit:list"), q).context["page"])  # noqa: E731
    assert [e.object_id for e in get(record="ISS-2026-000077")] == ["77"]
    assert [e.object_id for e in get(record="77", module="inventory")] == ["77"]
    assert [e.action for e in get(ip="192.168.10.")] == ["DOC_POST"]
    assert all(not e.success for e in get(outcome="failed"))


def test_manager_sees_and_exports_only_own_entries(client, manager, superadmin):
    record(action="SECRET_ADMIN_THING", module="test", user=superadmin)
    mine = record(action="MY_THING", module="test", user=manager)
    other = AuditLog.objects.get(action="SECRET_ADMIN_THING")
    client.force_login(manager)
    actions = {e.action for e in client.get(reverse("audit:list"), {"user": superadmin.username}).context["page"]}
    assert "SECRET_ADMIN_THING" not in actions and "MY_THING" in actions
    assert client.get(reverse("audit:entry", args=[other.pk])).status_code == 404
    assert client.get(reverse("audit:entry", args=[mine.pk])).status_code == 200
    wb = load_workbook(BytesIO(client.get(reverse("audit:export")).content))
    text = " ".join(str(c.value) for row in wb.active.iter_rows() for c in row)
    assert "MY_THING" in text and "SECRET_ADMIN_THING" not in text


def test_audit_export_is_xlsx_filtered_and_audited(client, superadmin, manager):
    record(action="KEEP_ME", module="test", user=manager)
    record(action="NOT_ME", module="test", user=manager)
    client.force_login(superadmin)
    r = client.get(reverse("audit:export"), {"action": "KEEP_ME"})
    assert r["Content-Type"].startswith("application/vnd.openxmlformats")
    assert "attachment;" in r["Content-Disposition"]
    rows = [[c.value for c in row] for row in load_workbook(BytesIO(r.content)).active.iter_rows()]
    flat = " ".join(str(v) for row in rows for v in row)
    assert "KEEP_ME" in flat and "NOT_ME" not in flat
    exp = AuditLog.objects.get(action="EXPORT")
    assert exp.user == superadmin and exp.after["rows"] == 1


def test_export_never_writes_formulas():
    r = xlsx_response("t.xlsx", "T", ["Name"], [['=HYPERLINK("http://evil","x")'], ["+1"], ["-2+3"], ["@SUM(A1)"], [5]])
    ws = load_workbook(BytesIO(r.content)).active
    cells = [ws.cell(row=i, column=1) for i in range(2, 7)]
    assert [c.data_type for c in cells[:4]] == ["s", "s", "s", "s"]
    assert cells[0].value.startswith("=HYPERLINK") and cells[4].value == 5


def test_user_activity_report(client, make_user, manager):
    mgmt = make_user(Role.MANAGEMENT)
    _entry_at(manager, _at(23), action="LOGIN_OK", module="accounts")
    _entry_at(manager, _at(10), action="LOGIN_FAIL", module="accounts")
    _entry_at(manager, _at(10, 5), action="PERM_DENIED", module="core")
    client.force_login(mgmt)
    rows = {r["username"]: r for r in client.get(reverse("audit:activity")).context["rows"]}
    m = rows[manager.username]
    assert (m["logins"], m["failed_logins"], m["denied"], m["after_hours"]) == (1, 1, 1, 1)
    r = client.get(reverse("audit:activity"), {"format": "xlsx"})
    assert r["Content-Type"].startswith("application/vnd.openxmlformats")
    assert AuditLog.objects.filter(action="EXPORT", object_type="user_activity").exists()


# --- Health checks ------------------------------------------------------------------


def test_nightly_checks_store_results_and_audit(superadmin, no_backup_alerts):
    call_command("nightly_checks")
    assert {c.kind for c in SystemCheck.objects.filter(ok=True)} == {"AUDIT_CHAIN", "RECONCILE"}
    assert AuditLog.objects.filter(action="AUDIT_CHAIN_CHECK", success=True).exists()
    assert AuditLog.objects.filter(action="STOCK_RECONCILE", success=True).exists()
    assert health.alerts() == []


def test_tampering_is_reported_to_super_admin(client, superadmin, manager):
    record(action="SOMETHING", module="test", user=manager)
    victim = AuditLog.objects.get(action="SOMETHING")
    with connection.cursor() as cur:
        cur.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cur.execute("ALTER TABLE audit_auditlog DISABLE TRIGGER USER")
        cur.execute("UPDATE audit_auditlog SET reason = 'edited' WHERE id = %s", [victim.pk])
        cur.execute("ALTER TABLE audit_auditlog ENABLE TRIGGER USER")
    with pytest.raises(CommandError, match="Audit chain check"):
        call_command("nightly_checks")
    client.force_login(superadmin)
    alerts = client.get(reverse("core:dashboard")).context["alerts"]
    assert any("audit chain check FAILED" in a for a in alerts)
    client.force_login(manager)  # only the Super Admin is alerted
    assert client.get(reverse("core:dashboard")).context["alerts"] == []


def test_stale_and_missing_checks_are_flagged(superadmin, no_backup_alerts):
    assert any("never run" in a for a in health.alerts())
    for kind in SystemCheck.Kind:
        SystemCheck.objects.create(kind=kind, ok=True, message="ok", checked_at=timezone.now() - timedelta(hours=30))
    assert all("26 hours" in a for a in health.alerts()) and len(health.alerts()) == 2


def test_health_page_and_run_now(client, superadmin, settings):
    client.force_login(superadmin)
    r = client.get(reverse("core:health"))
    assert r.status_code == 200
    body = r.content.decode()
    # Never shows connection secrets.
    assert settings.SECRET_KEY not in body
    db_password = settings.DATABASES["default"].get("PASSWORD")
    assert not db_password or db_password not in body
    client.post(reverse("core:health_run", args=["RECONCILE"]))
    check = SystemCheck.objects.get(kind="RECONCILE")
    assert check.ok and check.triggered_by == superadmin


# --- Security headers -------------------------------------------------------------


def test_security_headers(client, manager):
    r = client.get(reverse("accounts:login"))
    assert r["X-Frame-Options"] == "DENY"
    assert r["X-Content-Type-Options"] == "nosniff"
    assert r["Referrer-Policy"] == "same-origin"
    assert "camera=()" in r["Permissions-Policy"]
    csp = r["Content-Security-Policy"]
    assert "object-src 'none'" in csp and "script-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert r.cookies["cstore_csrf"]["httponly"]
    client.force_login(manager)
    r = client.get(reverse("inventory:summary"))
    assert "no-store" in r["Cache-Control"]
