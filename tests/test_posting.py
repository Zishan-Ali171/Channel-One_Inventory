"""T-INV / T-NEG / T-DUP: the posting service."""

import pytest
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.inventory import documents, posting
from apps.inventory.constants import DocStatus, DocType, Status
from apps.inventory.models import LedgerEntry, StockDocument, StockPosition
from apps.inventory.rules import RuleError
from apps.masterdata.models import AssetUnit

from .inventory_helpers import issue, make_item, make_person, qty, receive

pytestmark = pytest.mark.django_db
S = Status


@pytest.fixture
def mgr(make_user):
    return make_user(username="storemgr")


def test_receipt_creates_stock_ledger_and_number(mgr):
    item = make_item()
    doc = receive(mgr, item, n=5)
    assert doc.status == DocStatus.POSTED
    assert doc.doc_no == f"GRN-{timezone.localdate().year}-000001"
    assert qty(item, S.IN_HAND) == 5
    assert list(LedgerEntry.objects.filter(document=doc).values_list("status", "qty_delta")) == [(S.IN_HAND, 5)]
    assert AuditLog.objects.filter(action="DOC_POST", object_repr=doc.doc_no).exists()


def test_numbers_are_sequential_per_type(mgr):
    item = make_item()
    a, b = receive(mgr, item), receive(mgr, item)
    assert a.doc_no.endswith("000001") and b.doc_no.endswith("000002")


def test_issue_moves_stock_to_holder_and_balances(mgr):
    item, person = make_item(), make_person()
    receive(mgr, item, n=3)
    doc = posting.post(issue(mgr, item, person, n=2).pk, mgr)
    assert qty(item, S.IN_HAND) == 1 and qty(item, S.ISSUED, person) == 2
    assert sum(LedgerEntry.objects.filter(document=doc).values_list("qty_delta", flat=True)) == 0


def test_correspondent_and_out_station_buckets(mgr):
    item = make_item()
    corr, lead = make_person("CORRESPONDENT"), make_person()
    receive(mgr, item, n=4)
    posting.post(issue(mgr, item, corr, n=1, kind="CORRESPONDENT").pk, mgr)
    out = posting.post(issue(mgr, item, lead, n=2, kind="OUT_STATION").pk, mgr)
    assert qty(item, S.WITH_CORRESPONDENT, corr) == 1
    assert qty(item, S.OUT_STATION, lead, out.destination) == 2


def test_cannot_issue_more_than_available(mgr):
    item, person = make_item(), make_person()
    receive(mgr, item, n=1)
    with pytest.raises(RuleError, match="Only 1"):
        issue(mgr, item, person, n=2)


def test_posting_rechecks_stock_under_lock(mgr):
    """Two drafts made while stock was there; only the first can post (BR-05)."""
    item, p1, p2 = make_item(), make_person(), make_person()
    receive(mgr, item, n=1)
    d1, d2 = issue(mgr, item, p1), issue(mgr, item, p2)
    posting.post(d1.pk, mgr)
    with pytest.raises(posting.PostingError, match="Only 0"):
        posting.post(d2.pk, mgr)
    d2.refresh_from_db()
    assert d2.status == DocStatus.DRAFT and d2.doc_no is None
    assert qty(item, S.ISSUED, p2) == 0


def test_database_refuses_negative_position(mgr):
    item = make_item()
    receive(mgr, item, n=1)
    with pytest.raises(DatabaseError), transaction.atomic():
        StockPosition.objects.filter(item=item).update(qty=-1)


def test_post_twice_is_refused_and_harmless(mgr):
    item = make_item()
    doc = documents.create_draft(DocType.GRN, mgr)
    documents.add_line(doc, mgr, item=item, to_status=S.IN_HAND, qty=2)
    posting.post(doc.pk, mgr)
    with pytest.raises(posting.AlreadyPosted):
        posting.post(doc.pk, mgr)
    assert qty(item, S.IN_HAND) == 2


def test_same_idempotency_key_returns_same_draft(mgr):
    import uuid

    key = uuid.uuid4()
    a = documents.create_draft(DocType.GRN, mgr, idempotency_key=key)
    b = documents.create_draft(DocType.GRN, mgr, idempotency_key=key)
    assert a.pk == b.pk and StockDocument.objects.count() == 1


def test_posted_document_cannot_be_edited(mgr):
    item = make_item()
    doc = receive(mgr, item)
    with pytest.raises(RuleError, match="Only drafts"):
        documents.add_line(doc, mgr, item=item, to_status=S.IN_HAND, qty=1)
    with pytest.raises(RuleError):
        documents.update_header(doc, mgr, remarks="changed")


def test_ledger_is_append_only_in_database(mgr):
    receive(mgr, make_item())
    entry = LedgerEntry.objects.first()
    with pytest.raises(DatabaseError), transaction.atomic():
        LedgerEntry.objects.filter(pk=entry.pk).update(qty_delta=99)
    with pytest.raises(DatabaseError), transaction.atomic():
        LedgerEntry.objects.filter(pk=entry.pk).delete()


# --- serialized units -----------------------------------------------------------


def test_serial_receipt_creates_units(mgr):
    cam = make_item(serial=True)
    receive(mgr, cam, serials=["abc 123", "XYZ9"])
    units = AssetUnit.objects.filter(item=cam).order_by("serial_no")
    assert [u.serial_no for u in units] == ["ABC 123", "XYZ9"]
    assert all(u.status == S.IN_HAND for u in units)
    assert qty(cam, S.IN_HAND) == 2


def test_duplicate_serial_rejected(mgr):
    cam = make_item(serial=True)
    receive(mgr, cam, serials=["SN1"])
    doc = documents.create_draft(DocType.GRN, mgr)
    with pytest.raises(RuleError, match="already exists"):
        documents.add_line(doc, mgr, item=cam, to_status=S.IN_HAND, new_serial=" sn1 ")


def test_serial_issue_and_return_updates_unit(mgr):
    cam, person = make_item(serial=True), make_person()
    receive(mgr, cam, serials=["CAM1"])
    unit = AssetUnit.objects.get(item=cam)
    posting.post(issue(mgr, cam, person, unit=unit).pk, mgr)
    unit.refresh_from_db()
    assert (unit.status, unit.holder) == (S.ISSUED, person)
    ret = documents.create_draft(DocType.RET, mgr, holder=person)
    documents.add_returns(ret, mgr, [("unit", unit.pk, 1, S.DAMAGED)])
    posting.post(ret.pk, mgr)
    unit.refresh_from_db()
    assert (unit.status, unit.holder) == (S.DAMAGED, None)
    assert qty(cam, S.DAMAGED) == 1 and qty(cam, S.ISSUED, person) == 0


def test_unit_moved_by_other_document_is_detected(mgr):
    cam, p1, p2 = make_item(serial=True), make_person(), make_person()
    receive(mgr, cam, serials=["CAM1"])
    unit = AssetUnit.objects.get(item=cam)
    d1, d2 = issue(mgr, cam, p1, unit=unit), issue(mgr, cam, p2, unit=unit)
    posting.post(d1.pk, mgr)
    with pytest.raises(posting.PostingError, match="may have been moved"):
        posting.post(d2.pk, mgr)


# --- document types and rules -------------------------------------------------------


def test_full_cycle_receive_issue_return_maintenance_incident_writeoff(mgr, make_user):
    from apps.accounts.models import Role
    from apps.approvals import services as approvals

    agm = make_user(Role.MANAGEMENT, username="agm", perm_approver=True)
    item, person = make_item(), make_person()
    receive(mgr, item, n=3)
    posting.post(issue(mgr, item, person, n=2, kind="TEMPORARY").pk, mgr)
    ret = documents.create_draft(DocType.RET, mgr, holder=person)
    pos = StockPosition.objects.get(item=item, holder=person)
    documents.add_returns(ret, mgr, [("pos", pos.pk, 2, S.IN_HAND)])
    posting.post(ret.pk, mgr)
    mno = documents.create_draft(DocType.MNO, mgr, purpose="Lens fault", technician="Service centre")
    documents.add_line(mno, mgr, item=item, source="IN_HAND||", to_status=S.IN_MAINTENANCE, qty=1)
    posting.post(mno.pk, mgr)
    mni = documents.create_draft(DocType.MNI, mgr)
    documents.add_line(mni, mgr, item=item, source="IN_MAINTENANCE||", to_status=S.DAMAGED, qty=1)
    posting.post(mni.pk, mgr)
    inc = documents.create_draft(
        DocType.INC, mgr, incident_kind=S.MISSING, occurred_on=timezone.localdate(), purpose="Lost at venue"
    )
    documents.add_line(inc, mgr, item=item, source="IN_HAND||", to_status=S.MISSING, qty=1)
    posting.post(inc.pk, mgr)
    wof = documents.create_draft(DocType.WOF, mgr, reason_text="Not recoverable")
    documents.add_line(wof, mgr, item=item, source="MISSING||", to_status=S.WRITTEN_OFF, qty=1)
    with pytest.raises(posting.PostingError, match="needs approval"):
        posting.post(wof.pk, mgr)
    approvals.submit(wof, mgr)
    approvals.approve(wof, agm, "OK")
    assert qty(item, S.IN_HAND) == 1 and qty(item, S.DAMAGED) == 1 and qty(item, S.WRITTEN_OFF) == 1
    assert qty(item, S.MISSING) == 0


def test_write_off_only_from_missing_or_damaged(mgr):
    item = make_item()
    receive(mgr, item)
    wof = documents.create_draft(DocType.WOF, mgr, reason_text="x")
    with pytest.raises(RuleError, match="cannot take items from"):
        documents.add_line(wof, mgr, item=item, source="IN_HAND||", to_status=S.WRITTEN_OFF, qty=1)


def test_temporary_issue_needs_expected_return(mgr):
    item, person = make_item(), make_person()
    receive(mgr, item)
    doc = documents.create_draft(DocType.ISS, mgr, issue_kind="TEMPORARY", holder=person)
    documents.add_line(doc, mgr, item=item, source="IN_HAND||", to_status=S.ISSUED, qty=1)
    with pytest.raises(RuleError, match="expected return"):
        posting.post(doc.pk, mgr)


def test_cannot_issue_to_person_who_left(mgr):
    item, person = make_item(), make_person(employment_status="LEFT")
    receive(mgr, item)
    with pytest.raises(RuleError, match="not active"):
        posting.post(issue(mgr, item, person).pk, mgr)


def test_future_date_refused_and_backdating_limited(mgr, superadmin):
    from datetime import timedelta

    item = make_item()
    doc = documents.create_draft(DocType.GRN, mgr, doc_date=timezone.localdate() + timedelta(days=1))
    documents.add_line(doc, mgr, item=item, to_status=S.IN_HAND, qty=1)
    with pytest.raises(RuleError, match="future"):
        posting.post(doc.pk, mgr)
    old = documents.create_draft(DocType.GRN, mgr, doc_date=timezone.localdate() - timedelta(days=30))
    documents.add_line(old, mgr, item=item, to_status=S.IN_HAND, qty=1)
    with pytest.raises(RuleError, match="Super Administrator"):
        posting.post(old.pk, mgr)
    posting.post(old.pk, superadmin)


def test_opening_balance_only_super_admin(mgr, superadmin):
    item = make_item()
    doc = documents.create_draft(DocType.OPN, mgr)
    documents.add_line(doc, mgr, item=item, to_status=S.STOCK, qty=4)
    with pytest.raises(posting.PostingError, match="permission"):
        posting.post(doc.pk, mgr)
    posting.post(doc.pk, superadmin)
    assert qty(item, S.STOCK) == 4


def test_management_cannot_post(make_user):
    from apps.accounts.models import Role

    auditor = make_user(Role.MANAGEMENT)
    mgr = make_user()
    doc = documents.create_draft(DocType.GRN, mgr)
    documents.add_line(doc, mgr, item=make_item(), to_status=S.IN_HAND, qty=1)
    with pytest.raises(posting.PostingError, match="permission"):
        posting.post(doc.pk, auditor)


# --- reversal ----------------------------------------------------------------------


def test_reversal_restores_stock_and_only_once(mgr, superadmin):
    item, person = make_item(), make_person()
    receive(mgr, item, n=2)
    iss = posting.post(issue(mgr, item, person, n=2).pk, mgr)
    rev = documents.create_reversal(iss, superadmin, "Issued to the wrong person")
    posting.post(rev.pk, superadmin)
    assert qty(item, S.IN_HAND) == 2 and qty(item, S.ISSUED, person) == 0
    with pytest.raises(RuleError, match="already has a reversal"):
        documents.create_reversal(iss, superadmin, "again")
    with pytest.raises(RuleError, match="cannot itself be reversed"):
        documents.create_reversal(rev, superadmin, "undo the undo")


def test_reversal_fails_if_stock_moved_on(mgr, superadmin):
    item, person = make_item(), make_person()
    receive(mgr, item, n=1)
    grn_doc = StockDocument.objects.get(doc_type="GRN")
    posting.post(issue(mgr, item, person).pk, mgr)
    rev = documents.create_reversal(grn_doc, superadmin, "Duplicate receipt")
    with pytest.raises(posting.PostingError, match="Only 0"):
        posting.post(rev.pk, superadmin)


def test_reversal_of_serial_receipt_takes_unit_off_books(mgr, superadmin):
    cam = make_item(serial=True)
    grn = receive(mgr, cam, serials=["Z1"])
    posting.post(documents.create_reversal(grn, superadmin, "Wrong model").pk, superadmin)
    unit = AssetUnit.objects.get(item=cam)
    assert unit.status is None and qty(cam, S.IN_HAND) == 0


def test_reconcile_command_finds_no_differences(mgr):
    from django.core.management import call_command

    item, person = make_item(), make_person()
    receive(mgr, item, n=3)
    posting.post(issue(mgr, item, person, n=1).pk, mgr)
    call_command("reconcile_stock")
    assert AuditLog.objects.filter(action="STOCK_RECONCILE", success=True).exists()


def test_reconcile_detects_tampered_position(mgr):
    from django.core.management import CommandError, call_command

    item = make_item()
    receive(mgr, item, n=3)
    with connection.cursor() as cur:
        cur.execute("UPDATE inventory_stockposition SET qty = 7 WHERE item_id = %s", [item.pk])
    with pytest.raises(CommandError, match="difference"):
        call_command("reconcile_stock")
