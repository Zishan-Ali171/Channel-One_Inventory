"""T-AUD: append-only, hash-chained audit log."""

import pytest
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction

from apps.audit.models import AuditLog
from apps.audit.services import GENESIS_HASH, record, verify_chain


def test_entries_are_chained(make_user):
    user = make_user()
    a = record(action="A", module="t", user=user)
    b = record(action="B", module="t", user=user, before={"x": 1}, after={"x": 2}, reason="why")
    assert a.prev_hash == GENESIS_HASH or a.prev_hash  # first in this test DB may follow earlier rows
    assert b.prev_hash == a.hash
    ok, checked, bad, _ = verify_chain()
    assert ok and bad is None and checked >= 2


def test_user_details_are_copied(make_user):
    user = make_user(username="copyme")
    entry = record(action="A", module="t", user=user)
    assert entry.username == "copyme" and entry.role == user.role


def test_update_is_blocked_by_database(make_user):
    entry = record(action="A", module="t", user=make_user())
    with pytest.raises(DatabaseError), transaction.atomic():
        AuditLog.objects.filter(pk=entry.pk).update(action="CHANGED")


def test_delete_is_blocked_by_database(make_user):
    entry = record(action="A", module="t", user=make_user())
    with pytest.raises(DatabaseError), transaction.atomic():
        AuditLog.objects.filter(pk=entry.pk).delete()


def test_tampering_directly_in_database_is_detected(make_user):
    user = make_user()
    record(action="A", module="t", user=user)
    victim = record(action="B", module="t", user=user, after={"qty": 5})
    record(action="C", module="t", user=user)
    # Simulate someone with database owner rights bypassing the trigger.
    with connection.cursor() as cur:
        cur.execute("SET CONSTRAINTS ALL IMMEDIATE")  # flush deferred FK checks first
        cur.execute("ALTER TABLE audit_auditlog DISABLE TRIGGER audit_no_update_delete")
        cur.execute("UPDATE audit_auditlog SET after = '{\"qty\": 50}' WHERE id = %s", [victim.pk])
        cur.execute("ALTER TABLE audit_auditlog ENABLE TRIGGER audit_no_update_delete")
    ok, _, bad, message = verify_chain()
    assert not ok and bad == victim.pk and "modified" in message


def test_deleted_row_is_detected(make_user):
    user = make_user()
    record(action="A", module="t", user=user)
    victim = record(action="B", module="t", user=user)
    after = record(action="C", module="t", user=user)
    with connection.cursor() as cur:
        cur.execute("SET CONSTRAINTS ALL IMMEDIATE")  # flush deferred FK checks first
        cur.execute("ALTER TABLE audit_auditlog DISABLE TRIGGER audit_no_update_delete")
        cur.execute("DELETE FROM audit_auditlog WHERE id = %s", [victim.pk])
        cur.execute("ALTER TABLE audit_auditlog ENABLE TRIGGER audit_no_update_delete")
    ok, _, bad, _ = verify_chain()
    assert not ok and bad == after.pk


def test_verify_command_reports_ok(make_user, capsys):
    record(action="A", module="t", user=make_user())
    call_command("verify_audit_chain")
    assert "OK" in capsys.readouterr().out
    assert AuditLog.objects.filter(action="AUDIT_CHAIN_CHECK", success=True).exists()


def test_ip_and_browser_are_captured(client, make_user):
    user = make_user(username="ipuser")
    client.post(
        "/accounts/login/",
        {"username": "ipuser", "password": "Correct-Horse-42!"},
        REMOTE_ADDR="10.0.5.21",
        HTTP_USER_AGENT="TestBrowser/1.0",
    )
    entry = AuditLog.objects.get(action="LOGIN_OK", user=user)
    assert entry.ip == "10.0.5.21" and entry.user_agent == "TestBrowser/1.0"
