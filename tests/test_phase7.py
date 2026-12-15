"""Phase 7 (task 7.1): cases from the test plan that earlier phases did not cover yet."""

import random
from datetime import datetime, timedelta
from io import BytesIO

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook, load_workbook

from apps.accounts.models import Role
from apps.approvals import services as approvals
from apps.approvals.models import ApprovalSwitch
from apps.audit.models import AuditLog
from apps.core.health import run_reconcile
from apps.inventory import documents, posting, queries
from apps.inventory.constants import ACTIVE, DocStatus, DocType
from apps.inventory.constants import Status as S
from apps.inventory.models import StockDocument, StockPosition
from apps.inventory.rules import RuleError

from .conftest import PASSWORD
from .inventory_helpers import issue, make_item, make_person, qty, receive

pytestmark = pytest.mark.django_db
WRONG_PASSWORD = "deliberately-wrong"  # pragma: allowlist secret (test value)


def post(doc_type, user, lines, **header):
    doc = documents.create_draft(doc_type, user, **header)
    for item, source, to, n in lines:
        documents.add_line(doc, user, item=item, source=source, to_status=to, qty=n)
    return posting.post(doc.pk, user)


@pytest.fixture
def mgr(make_user):
    return make_user(Role.STORE_MANAGER, username="p7_mgr")


# --- T-AUTH ---------------------------------------------------------------------------------


def test_lockout_lifts_after_cool_off(client, make_user, settings):
    from axes.models import AccessAttempt

    make_user(username="p7_lock2")
    url = reverse("accounts:login")
    for _ in range(settings.AXES_FAILURE_LIMIT):
        client.post(url, {"username": "p7_lock2", "password": WRONG_PASSWORD})
    assert client.post(url, {"username": "p7_lock2", "password": PASSWORD}).status_code == 429
    # Let the cool-off period pass (15 minutes by default).
    AccessAttempt.objects.update(attempt_time=timezone.now() - settings.AXES_COOLOFF_TIME - timedelta(minutes=1))
    resp = client.post(url, {"username": "p7_lock2", "password": PASSWORD})
    assert resp.status_code == 302, "locked account must open again after the cool-off"


# --- T-INV ----------------------------------------------------------------------------------


def test_partial_return_and_each_return_target(mgr):
    item, person = make_item(), make_person()
    receive(mgr, item, n=6)
    posting.post(issue(mgr, item, person, n=5).pk, mgr)
    ret = documents.create_draft(DocType.RET, mgr, holder=person)
    pos = StockPosition.objects.get(item=item, holder=person)
    documents.add_returns(ret, mgr, [("pos", pos.pk, 1, S.IN_HAND)])
    documents.add_returns(ret, mgr, [("pos", pos.pk, 1, S.STOCK)])
    documents.add_returns(ret, mgr, [("pos", pos.pk, 1, S.DAMAGED)])
    documents.add_returns(ret, mgr, [("pos", pos.pk, 1, S.IN_MAINTENANCE)])
    posting.post(ret.pk, mgr)
    assert qty(item, S.ISSUED, holder=person) == 1, "one still out: a partial return"
    assert (qty(item, S.IN_HAND), qty(item, S.STOCK), qty(item, S.DAMAGED), qty(item, S.IN_MAINTENANCE)) == (2, 1, 1, 1)


def test_cannot_return_more_than_the_holder_has(mgr):
    item, person = make_item(), make_person()
    receive(mgr, item, n=3)
    posting.post(issue(mgr, item, person, n=1).pk, mgr)
    ret = documents.create_draft(DocType.RET, mgr, holder=person)
    pos = StockPosition.objects.get(item=item, holder=person)
    with pytest.raises(RuleError):
        documents.add_returns(ret, mgr, [("pos", pos.pk, 2, S.IN_HAND)])
        posting.post(ret.pk, mgr)
    assert qty(item, S.ISSUED, holder=person) == 1


def test_in_hand_and_stock_moves_both_ways(mgr):
    item = make_item()
    receive(mgr, item, n=4)
    post(DocType.MOV, mgr, [(item, "IN_HAND||", S.STOCK, 3)])
    post(DocType.MOV, mgr, [(item, "STOCK||", S.IN_HAND, 1)])
    assert (qty(item, S.IN_HAND), qty(item, S.STOCK)) == (2, 2)


def test_recovery_from_missing(mgr):
    item = make_item()
    receive(mgr, item, n=2)
    post(
        DocType.INC,
        mgr,
        [(item, "IN_HAND||", S.MISSING, 2)],
        incident_kind=S.MISSING,
        occurred_on=timezone.localdate(),
        purpose="Left at venue",
    )
    post(DocType.RCV, mgr, [(item, "MISSING||", S.IN_HAND, 1)], purpose="Found in van")
    assert (qty(item, S.MISSING), qty(item, S.IN_HAND)) == (1, 1)


def test_adjustment_plus_and_minus_when_switch_off(mgr, superadmin):
    ApprovalSwitch.objects.update_or_create(doc_type=DocType.ADJ, defaults={"requires_approval": False})
    item = make_item()
    receive(mgr, item, n=5)
    post(DocType.ADJ, mgr, [(item, "", S.STOCK, 2)], reason_code="COUNT", reason_text="Found two")
    post(DocType.ADJ, mgr, [(item, "IN_HAND||", "", 3)], reason_code="COUNT", reason_text="Count short")
    assert (qty(item, S.STOCK), qty(item, S.IN_HAND)) == (2, 2)
    assert run_reconcile().ok


def test_random_movements_keep_totals_and_ledger_consistent(mgr):
    """BR-01/02: Total = sum of the status columns = ledger sum, after any sequence of postings."""
    rng = random.Random(20261215)
    items = [make_item(name=f"Random item {i}") for i in range(3)]
    people = [make_person(name=f"Random holder {i}") for i in range(3)]
    for it in items:
        receive(mgr, it, n=20)
    moves = 0
    for _ in range(60):
        it = rng.choice(items)
        op = rng.choice(["issue", "return", "mov", "mno", "mni", "inc"])
        try:
            if op == "issue" and qty(it, S.IN_HAND):
                posting.post(issue(mgr, it, rng.choice(people), n=rng.randint(1, qty(it, S.IN_HAND))).pk, mgr)
            elif op == "return":
                pos = StockPosition.objects.filter(item=it, status=S.ISSUED, qty__gt=0).first()
                if pos:
                    ret = documents.create_draft(DocType.RET, mgr, holder=pos.holder)
                    documents.add_returns(
                        ret,
                        mgr,
                        [("pos", pos.pk, rng.randint(1, pos.qty), rng.choice([S.IN_HAND, S.STOCK, S.DAMAGED]))],
                    )
                    posting.post(ret.pk, mgr)
            elif op == "mov" and qty(it, S.IN_HAND):
                post(DocType.MOV, mgr, [(it, "IN_HAND||", S.STOCK, rng.randint(1, qty(it, S.IN_HAND)))])
            elif op == "mno" and qty(it, S.STOCK):
                post(DocType.MNO, mgr, [(it, "STOCK||", S.IN_MAINTENANCE, 1)], purpose="fault", technician="x")
            elif op == "mni" and qty(it, S.IN_MAINTENANCE):
                post(DocType.MNI, mgr, [(it, "IN_MAINTENANCE||", rng.choice([S.IN_HAND, S.DAMAGED]), 1)])
            elif op == "inc" and qty(it, S.IN_HAND):
                post(
                    DocType.INC,
                    mgr,
                    [(it, "IN_HAND||", S.MISSING, 1)],
                    incident_kind=S.MISSING,
                    occurred_on=timezone.localdate(),
                    purpose="lost",
                )
            else:
                continue
            moves += 1
        except RuleError:
            continue
    assert moves > 30
    for group in queries.daily_summary():
        for row in group["rows"]:
            if row["item"] in items:
                assert row["total"] == sum(row["cols"]) == 20, row
    assert run_reconcile().ok


# --- T-APR ------------------------------------------------------------------------------------


def test_reject_requires_a_reason(mgr, make_user):
    agm = make_user(Role.MANAGEMENT, username="p7_agm", perm_approver=True)
    item = make_item()
    receive(mgr, item, n=1)
    post(
        DocType.INC,
        mgr,
        [(item, "IN_HAND||", S.DAMAGED, 1)],
        incident_kind=S.DAMAGED,
        occurred_on=timezone.localdate(),
        purpose="dropped",
    )
    wof = documents.create_draft(DocType.WOF, mgr, reason_text="Beyond repair")
    documents.add_line(wof, mgr, item=item, source="DAMAGED||", to_status=S.WRITTEN_OFF, qty=1)
    approvals.submit(wof, mgr)
    with pytest.raises(RuleError, match="reason"):
        approvals.reject(wof, agm, "   ")
    approvals.reject(wof, agm, "Send it for repair first")
    wof.refresh_from_db()
    assert wof.status == DocStatus.REJECTED and qty(item, S.DAMAGED) == 1


# --- T-TZ -------------------------------------------------------------------------------------


def test_dhaka_midnight_dates(mgr, monkeypatch):
    item = make_item()
    # 00:30 in Dhaka on 10 Dec is still 9 Dec in UTC.
    moment = timezone.make_aware(datetime(2026, 12, 10, 0, 30))
    assert moment.astimezone(timezone.get_fixed_timezone(0)).day == 9
    monkeypatch.setattr("django.utils.timezone.now", lambda: moment)
    doc = receive(mgr, item, n=2)
    doc.refresh_from_db()
    assert str(doc.doc_date) == "2026-12-10", "document date follows Dhaka, not UTC"
    before = timezone.make_aware(datetime(2026, 12, 10, 0, 15))
    after = timezone.make_aware(datetime(2026, 12, 10, 0, 45))

    def total(at):
        return sum(r["total"] for g in queries.daily_summary(at=at) for r in g["rows"] if r["item"] == item)

    assert (total(before), total(after)) == (0, 2)


# --- T-AUD: every event family in FR-AUD-02 is written ------------------------------------------


def test_every_audited_event_family_is_recorded(client, make_user, superadmin, mgr, settings, tmp_path):
    settings.PRIVATE_MEDIA_ROOT = tmp_path
    agm = make_user(Role.MANAGEMENT, username="p7_agm2", perm_approver=True)
    login = reverse("accounts:login")
    client.post(login, {"username": "p7_mgr", "password": WRONG_PASSWORD})  # failure
    client.post(login, {"username": "p7_mgr", "password": PASSWORD})  # login
    client.get(reverse("accounts:user_list"))  # denied
    client.post(reverse("accounts:logout"))  # logout
    for _ in range(settings.AXES_FAILURE_LIMIT + 1):
        client.post(login, {"username": "p7_agm2", "password": WRONG_PASSWORD})  # lockout
    client.force_login(superadmin)
    from .test_users_admin import create_payload

    client.post(reverse("accounts:user_create"), create_payload())
    client.post(reverse("masterdata:create", args=["vendors"]), {"name": "Audit vendor"})
    client.post(reverse("approvals:switch_set"), {"doc_type": "MOV", "requires_approval": "1", "reason": "test"})
    item, person = make_item(), make_person()
    receive(mgr, item, n=2)
    doc = issue(mgr, item, person, n=1)
    posting.post(doc.pk, mgr)
    rev = documents.create_reversal(doc, superadmin, "Issued to the wrong person")
    posting.post(rev.pk, superadmin)
    wof_item = make_item()
    receive(mgr, wof_item)
    post(
        DocType.INC,
        mgr,
        [(wof_item, "IN_HAND||", S.MISSING, 1)],
        incident_kind=S.MISSING,
        occurred_on=timezone.localdate(),
        purpose="lost",
    )
    wof = documents.create_draft(DocType.WOF, mgr, reason_text="gone")
    documents.add_line(wof, mgr, item=wof_item, source="MISSING||", to_status=S.WRITTEN_OFF, qty=1)
    approvals.submit(wof, mgr)
    approvals.approve(wof, agm, "ok")
    wb = Workbook()
    wb.active.title = "Data"
    wb.active.append(["Name"])
    wb.active.append(["Imported vendor"])
    buf = BytesIO()
    wb.save(buf)
    client.post(reverse("imports:upload", args=["VENDORS"]), {"file": SimpleUploadedFile("v.xlsx", buf.getvalue())})
    client.get(reverse("reports:report", args=["RPT-02"]), {"format": "xlsx"})
    settings.BACKUP_DIR = ""
    client.post(reverse("backups:run"))
    actions = set(AuditLog.objects.values_list("action", flat=True))
    expected = {
        "LOGIN_FAIL",
        "LOGIN_OK",
        "LOGOUT",
        "LOGIN_LOCKED",
        "PERM_DENIED",  # sign-in and access
        "USER_CREATE",
        "VENDOR_CREATE",
        "APPROVAL_SWITCH",  # users, master data, settings
        "DOC_CREATE",
        "DOC_POST",
        "DOC_SUBMIT",
        "DOC_APPROVE",  # documents
        "IMPORT_UPLOAD",
        "EXPORT",
        "BACKUP",  # imports, exports, backups
    }
    assert expected <= actions, f"missing: {sorted(expected - actions)}"


# --- T-IMP: the migration's opening-balance workbook imports and posts to the sheet's figures ---------


def test_migration_workbook_round_trip_to_balances(client, superadmin, tmp_path):
    from apps.legacy.archive import create_archive
    from apps.legacy.migrate import run

    from .test_legacy import _save, _summary_sheet  # synthetic workbook helpers

    src = tmp_path / "src"
    _save(src / "Summary-2026" / "12 December-2026.xlsx", {"02-12-2026": _summary_sheet(issue=0, total=4)})
    archive = create_archive(src, tmp_path / "arc")
    cam, lens, tripod = make_item(name="Test Camera Z"), make_item(name="Odd Lens"), make_item(name="Test Tripod")
    out, _ = run(archive, today=datetime(2026, 12, 15).date())
    wb = load_workbook(out / "opening-balance.xlsx")
    del wb["Held - needs holders"]  # held stock needs holders first; not part of this check
    buf = BytesIO()
    wb.save(buf)
    client.force_login(superadmin)
    client.post(reverse("imports:upload", args=["OPENING"]), {"file": SimpleUploadedFile("ob.xlsx", buf.getvalue())})
    from apps.imports.models import ImportBatch

    batch = ImportBatch.objects.get()
    assert batch.error_rows == 0, batch.rows
    client.post(reverse("imports:confirm", args=[batch.pk]), {"mode": "all"})
    for doc in StockDocument.objects.filter(doc_type=DocType.OPN):
        posting.post(doc.pk, superadmin)
    # Sheet: camera Stock 1 + In Hand 3; lens In Hand 1; tripod In Hand 2 (held 2 left out).
    assert (qty(cam, S.STOCK), qty(cam, S.IN_HAND)) == (1, 3)
    assert qty(lens, S.IN_HAND) == 1 and qty(tripod, S.IN_HAND) == 2
    assert sum(p.qty for p in StockPosition.objects.filter(status__in=ACTIVE)) == 7


# --- UAT walk-through finding: picking a serialized item by code must offer its units ---------


def test_serialized_item_offers_its_units(mgr):
    cam, a, b = make_item(serial=True, name="Picker cam"), make_person(name="Holder A"), make_person(name="Holder B")
    receive(mgr, cam, serials=["PK-1", "PK-2", "PK-3"])
    unit1 = cam.units.get(serial_no="PK-1")
    posting.post(issue(mgr, cam, a, unit=unit1).pk, mgr)
    unit2 = cam.units.get(serial_no="PK-2")
    posting.post(issue(mgr, cam, b, unit=unit2).pk, mgr)
    iss = documents.create_draft(DocType.ISS, mgr, issue_kind="PERMANENT", holder=b)
    labels = [u["label"] for u in documents.line_options(iss, cam)["units"]]
    assert labels == ["S/N PK-3"], "only units in the store can be issued"
    ret = documents.create_draft(DocType.RET, mgr, holder=a)
    assert [u["ref"] for u in documents.line_options(ret, cam)["units"]] == [f"unit:{unit1.pk}"]
    qty_item = make_item()
    assert documents.line_options(iss, qty_item)["units"] == []


# --- UAT round 1 findings (15 Dec 2026) -------------------------------------------------------------


def test_admin_password_reset_lifts_the_lockout(client, make_user, settings):
    target = make_user(username="p7_locked")
    admin = make_user(Role.SUPER_ADMIN, username="p7_admin")
    url = reverse("accounts:login")
    for _ in range(settings.AXES_FAILURE_LIMIT):
        client.post(url, {"username": "p7_locked", "password": WRONG_PASSWORD})
    assert client.post(url, {"username": "p7_locked", "password": PASSWORD}).status_code == 429
    admin_client = type(client)()
    admin_client.force_login(admin)
    temp = "Temporary-" + PASSWORD
    admin_client.post(reverse("accounts:user_set_password", args=[target.pk]), {"password1": temp, "password2": temp})
    assert client.post(url, {"username": "p7_locked", "password": temp}).status_code == 302
    entry = AuditLog.objects.filter(action="USER_PASSWORD_RESET", object_id=str(target.pk)).latest("id")
    assert entry.after["failed_attempts_cleared"] >= 1


def test_maintenance_report_includes_items_returned_faulty(mgr):
    from apps.reports.registry import rpt11

    mic, holder = make_item(name="Field mic"), make_person(name="Field team")
    receive(mgr, mic, n=2)
    posting.post(issue(mgr, mic, holder, n=2).pk, mgr)
    ret = documents.create_draft(DocType.RET, mgr, holder=holder)
    pos = StockPosition.objects.get(item=mic, holder=holder)
    documents.add_returns(ret, mgr, [("pos", pos.pk, 1, S.IN_HAND)])
    documents.add_returns(ret, mgr, [("pos", pos.pk, 1, S.IN_MAINTENANCE)])
    posting.post(ret.pk, mgr)
    rows = [r for r in rpt11({}) if r["item"] == "Field mic"]
    assert len(rows) == 1 and rows[0]["problem"] == "Came back faulty from Field team"


def test_maintenance_report_matches_quantity_returns_first_in_first_out(mgr):
    from apps.reports.registry import rpt11

    mic = make_item(name="Qty mic")
    receive(mgr, mic, n=3)
    for _ in range(2):
        mno = documents.create_draft(DocType.MNO, mgr, technician="Workshop", purpose="No sound")
        documents.add_line(mno, mgr, item=mic, source="IN_HAND||", to_status=S.IN_MAINTENANCE, qty=1)
        posting.post(mno.pk, mgr)
    mni = documents.create_draft(DocType.MNI, mgr, technician="Workshop", purpose="Fixed")
    documents.add_line(mni, mgr, item=mic, source="IN_MAINTENANCE||", to_status=S.IN_HAND, qty=1)
    posting.post(mni.pk, mgr)
    rows = [r for r in rpt11({}) if r["item"] == "Qty mic"]
    assert [bool(r["returned_on"]) for r in rows] == [True, False]
    assert [r["doc_no"] for r in rpt11({"mnt_state": "open"}) if r["item"] == "Qty mic"] == [rows[1]["doc_no"]]
