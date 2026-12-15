"""Phase 6 imports: template → upload → preview → confirm; permissions; nothing saved before confirm."""

from io import BytesIO

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from openpyxl import Workbook, load_workbook

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.imports.models import ImportBatch
from apps.imports.specs import SPECS
from apps.inventory.constants import DocStatus, DocType, Status
from apps.inventory.models import StockDocument, StockPosition
from apps.masterdata.models import Item, Person, Vendor

from .inventory_helpers import make_item, make_person

pytestmark = pytest.mark.django_db


def xlsx(headers, rows, name="data.xlsx"):
    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    ws.append(headers)
    for r in rows:
        ws.append(r)
    buf = BytesIO()
    wb.save(buf)
    return SimpleUploadedFile(name, buf.getvalue())


def upload(client, kind, file):
    resp = client.post(reverse("imports:upload", args=[kind]), {"file": file})
    assert resp.status_code == 302
    return ImportBatch.objects.order_by("-pk").first(), resp


@pytest.mark.parametrize("kind", list(SPECS))
def test_templates_download_with_headers(client, superadmin, kind):
    client.force_login(superadmin)
    resp = client.get(reverse("imports:template", args=[kind]))
    assert resp.status_code == 200
    wb = load_workbook(BytesIO(resp.content))
    headers = [c.value for c in wb["Data"][1]]
    assert headers[0].replace(" *", "") == SPECS[kind].columns[0].header
    assert "How to fill" in wb.sheetnames


def test_preview_saves_nothing_and_flags_problems(client, superadmin):
    Vendor.objects.create(name="Old Vendor")
    client.force_login(superadmin)
    f = xlsx(
        ["Name *", "Phone", "Address"],
        [["New Vendor", "017", "Dhaka"], ["old vendor", "", ""], ["New Vendor", "", ""], ["", "018", ""]],
    )
    batch, _ = upload(client, "VENDORS", f)
    assert Vendor.objects.count() == 1, "preview must not save"
    errors = {r["row"]: r["errors"] for r in batch.rows}
    assert errors[2] == []
    assert "already exists" in errors[3][0]
    assert "earlier in this file" in errors[4][0]
    assert "required" in errors[5][0]
    page = client.get(reverse("imports:batch", args=[batch.pk])).content.decode()
    assert "already exists" in page and "3 with problems" in page
    assert AuditLog.objects.filter(action="IMPORT_UPLOAD").exists()


def test_confirm_all_refused_with_errors_then_valid_only(client, superadmin):
    client.force_login(superadmin)
    batch, _ = upload(client, "VENDORS", xlsx(["Name", "Phone"], [["V One", ""], ["", "x"]]))
    client.post(reverse("imports:confirm", args=[batch.pk]), {"mode": "all"})
    assert not Vendor.objects.exists()
    client.post(reverse("imports:confirm", args=[batch.pk]), {"mode": "valid"})
    assert list(Vendor.objects.values_list("name", flat=True)) == ["V One"]
    batch.refresh_from_db()
    assert batch.state == ImportBatch.State.IMPORTED and batch.result["skipped"] == 1
    assert AuditLog.objects.filter(action="VENDOR_CREATE").count() == 1
    assert AuditLog.objects.filter(action="IMPORT_CONFIRM").exists()
    # A second confirm does nothing.
    client.post(reverse("imports:confirm", args=[batch.pk]), {"mode": "valid"})
    assert Vendor.objects.count() == 1


def test_confirm_revalidates(client, superadmin):
    client.force_login(superadmin)
    batch, _ = upload(client, "VENDORS", xlsx(["Name"], [["Late Vendor"]]))
    Vendor.objects.create(name="Late Vendor")  # someone added it in between
    client.post(reverse("imports:confirm", args=[batch.pk]), {"mode": "all"})
    assert Vendor.objects.filter(name="Late Vendor").count() == 1
    batch.refresh_from_db()
    assert batch.state == ImportBatch.State.PREVIEW


@pytest.mark.parametrize(
    "content, message",
    [(b"name,phone\nX,1\n", "not an Excel"), (None, "Missing column")],
)
def test_bad_files_rejected(client, superadmin, content, message):
    client.force_login(superadmin)
    f = SimpleUploadedFile("x.xlsx", content) if content else xlsx(["Phone"], [["1"]])
    _batch, resp = upload(client, "VENDORS", f)
    assert not ImportBatch.objects.exists()
    page = client.get(resp.url).content.decode()
    assert message in page


def test_manager_needs_import_flag_and_creates_proposals(client, make_user):
    plain = make_user(Role.STORE_MANAGER, username="i_plain")
    client.force_login(plain)
    assert client.get(reverse("imports:index")).status_code == 403
    flagged = make_user(Role.STORE_MANAGER, username="i_flag", perm_import=True)
    client.force_login(flagged)
    assert client.get(reverse("imports:index")).status_code == 200
    assert client.get(reverse("imports:template", args=["OPENING"])).status_code == 403
    assert client.get(reverse("imports:template", args=["UNITS"])).status_code == 403
    f = xlsx(["Name", "Category", "Unit", "Tracking", "Min stock"], [["Imported tripod", "B", "PCS", "Quantity", "2"]])
    batch, _ = upload(client, "ITEMS", f)
    client.post(reverse("imports:confirm", args=[batch.pk]), {"mode": "all"})
    item = Item.objects.get(name="Imported tripod")
    assert (
        not item.is_active and item.proposed_by == flagged and item.item_code.startswith(item.category.item_code_prefix)
    )
    assert AuditLog.objects.filter(action="ITEM_PROPOSE").exists()


def test_only_uploader_confirms(client, superadmin, make_user):
    other = make_user(Role.SUPER_ADMIN, username="i_other_super")
    client.force_login(superadmin)
    batch, _ = upload(client, "VENDORS", xlsx(["Name"], [["Mine"]]))
    client.force_login(other)
    client.post(reverse("imports:confirm", args=[batch.pk]), {"mode": "all"})
    assert not Vendor.objects.exists()


def test_people_import_checks_districts_and_ids(client, superadmin):
    make_person(name="Existing", employee_id="E-1")
    client.force_login(superadmin)
    f = xlsx(
        ["Name", "Type", "Employee ID", "District"],
        [
            ["Corr A", "Correspondent", "", "Rajshahi"],
            ["Corr B", "Correspondent", "", ""],
            ["Staff C", "Staff", "e-1", ""],
            ["Staff D", "Robot", "", ""],
            ["Staff E", "Staff", "", "Atlantis"],
        ],
    )
    batch, _ = upload(client, "PEOPLE", f)
    errs = {r["row"]: " ".join(r["errors"]) for r in batch.rows}
    assert errs[2] == ""
    assert "needs a district" in errs[3]
    assert "already exists" in errs[4]
    assert "Type must be" in errs[5]
    assert "districts" in errs[6]
    client.post(reverse("imports:confirm", args=[batch.pk]), {"mode": "valid"})
    assert Person.objects.get(name="Corr A").district.name == "Rajshahi"


OPENING_HEADERS = ["Item code", "Status", "Qty", "Serial", "Holder", "District", "Unit cost"]


def test_opening_balance_creates_drafts_only(client, superadmin):
    cam = make_item(serial=True, name="Open cam")
    bat = make_item(name="Open battery")
    holder = make_person(name="Open Holder", employee_id="OH-1")
    client.force_login(superadmin)
    f = xlsx(
        OPENING_HEADERS,
        [
            [cam.item_code, "In Hand", 1, "OC-1", "", "", 90000],
            [cam.item_code, "Issue", 1, "OC-2", "OH-1", "", ""],
            [bat.item_code, "Stock", 7, "", "", "", ""],
            [bat.item_code, "Out Station", 2, "", "OH-1", "Bogura", ""],
            ["NOPE-1", "Stock", 1, "", "", "", ""],
            [cam.item_code, "Stock", 1, "", "", "", ""],
            [bat.item_code, "Issue", 1, "", "", "", ""],
            [cam.item_code, "In Hand", 1, "OC-1", "", "", ""],
        ],
    )
    batch, _ = upload(client, "OPENING", f)
    errs = {r["row"]: " ".join(r["errors"]) for r in batch.rows}
    assert errs[2] == errs[3] == errs[4] == errs[5] == ""
    assert "Unknown" in errs[6]
    assert "give the serial" in errs[7]
    assert "needs a holder" in errs[8]
    assert "earlier in this file" in errs[9]
    assert not StockDocument.objects.filter(doc_type=DocType.OPN).exists(), "preview must leave no drafts"
    client.post(reverse("imports:confirm", args=[batch.pk]), {"mode": "valid"})
    docs = StockDocument.objects.filter(doc_type=DocType.OPN)
    assert docs.count() == 3  # store / holder / holder + district
    assert set(docs.values_list("status", flat=True)) == {DocStatus.DRAFT}
    assert docs.get(holder=holder, destination__isnull=True).lines.count() == 1
    assert not StockPosition.objects.filter(qty__gt=0).exists(), "nothing on the books until posted"


def test_opening_balance_drafts_post_cleanly(client, superadmin):
    from apps.inventory import posting

    bat = make_item(name="Post battery")
    client.force_login(superadmin)
    batch, _ = upload(client, "OPENING", xlsx(OPENING_HEADERS, [[bat.item_code, "In Hand", 5, "", "", "", ""]]))
    client.post(reverse("imports:confirm", args=[batch.pk]), {"mode": "all"})
    doc = StockDocument.objects.get(doc_type=DocType.OPN)
    posting.post(doc.pk, superadmin)
    assert StockPosition.objects.get(item=bat, status=Status.IN_HAND).qty == 5


def test_unit_details_update_existing_units(client, superadmin):
    from .inventory_helpers import receive

    cam = make_item(serial=True, name="Unit cam")
    receive(superadmin, cam, serials=["UC-1"])
    client.force_login(superadmin)
    f = xlsx(
        ["Item code", "Serial", "Unit label", "Asset tag", "Warranty until"],
        [[cam.item_code, "uc-1", "Unit-7", "TAG-9", "31-12-2027"], [cam.item_code, "UC-404", "", "", ""]],
    )
    batch, _ = upload(client, "UNITS", f)
    assert batch.error_rows == 1
    client.post(reverse("imports:confirm", args=[batch.pk]), {"mode": "valid"})
    unit = cam.units.get()
    assert (unit.unit_label, unit.asset_tag, str(unit.warranty_until)) == ("Unit-7", "TAG-9", "2027-12-31")
    entry = AuditLog.objects.get(action="ASSETUNIT_UPDATE")
    assert entry.after["unit_label"] == "Unit-7"


def test_discard(client, superadmin):
    client.force_login(superadmin)
    batch, _ = upload(client, "VENDORS", xlsx(["Name"], [["Gone"]]))
    client.post(reverse("imports:discard", args=[batch.pk]))
    batch.refresh_from_db()
    assert batch.state == ImportBatch.State.DISCARDED
    client.post(reverse("imports:confirm", args=[batch.pk]), {"mode": "all"})
    assert not Vendor.objects.exists()
