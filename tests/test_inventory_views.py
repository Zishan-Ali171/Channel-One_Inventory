"""Inventory and master-data screens: permissions per role and end-to-end flows over HTTP."""

import uuid
from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.inventory import posting
from apps.inventory.constants import DocStatus, Status
from apps.inventory.models import Attachment, StockCount, StockDocument
from apps.masterdata.models import AssetUnit, Category, Item, Person, UnitOfMeasure

from .inventory_helpers import issue, make_item, make_person, qty, receive

pytestmark = pytest.mark.django_db
SUPER, MANAGER, MGMT = Role.SUPER_ADMIN, Role.STORE_MANAGER, Role.MANAGEMENT


@pytest.fixture
def stocked(make_user):
    mgr = make_user(username="seedmgr")
    item, cam, card = (
        make_item(name="Battery"),
        make_item(serial=True, name="Sony Z200"),
        make_item(serial=True, category="G", name="SD Card 64GB"),
    )
    receive(mgr, item, n=5)
    receive(mgr, cam, serials=["Z1"])
    receive(mgr, card, serials=["C13"])
    person = make_person(name="Rahim")
    doc = posting.post(issue(mgr, item, person, n=1).pk, mgr)
    return {
        "mgr": mgr,
        "item": item,
        "cam": cam,
        "card": card,
        "person": person,
        "doc": doc,
        "unit": AssetUnit.objects.get(item=cam),
    }


READ_PAGES = ["inventory:summary", "inventory:documents", "inventory:overdue", "inventory:cards", "inventory:counts"]


@pytest.mark.parametrize("role", [SUPER, MANAGER, MGMT])
def test_every_role_can_read_inventory(client, make_user, stocked, role):
    client.force_login(make_user(role))
    for name in READ_PAGES:
        assert client.get(reverse(name)).status_code == 200, name
    for url in [
        reverse("inventory:document", args=[stocked["doc"].pk]),
        reverse("inventory:print", args=[stocked["doc"].pk]),
        reverse("inventory:item", args=[stocked["item"].pk]),
        reverse("inventory:unit", args=[stocked["unit"].pk]),
        reverse("inventory:person", args=[stocked["person"].pk]),
        reverse("masterdata:list", args=["items"]),
        reverse("masterdata:list", args=["people"]),
    ]:
        assert client.get(url).status_code == 200, url


def test_summary_as_of_past_moment(client, make_user, stocked):
    client.force_login(make_user(MGMT))
    before = (timezone.localtime() - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
    body = client.get(reverse("inventory:summary"), {"at": before}).content.decode()
    assert "as of" in body
    now_body = client.get(reverse("inventory:summary")).content.decode()
    assert "Battery" in now_body


@pytest.mark.parametrize(
    "url_name, args",
    [("inventory:create", ["ISS"]), ("inventory:create", ["GRN"]), ("masterdata:create", ["departments"])],
)
def test_management_is_read_only(client, make_user, url_name, args):
    client.force_login(make_user(MGMT))
    assert client.get(reverse(url_name, args=args)).status_code == 403


def test_management_cannot_post_or_issue_cards_by_crafted_request(client, make_user, stocked):
    client.force_login(make_user(MGMT))
    draft = issue(stocked["mgr"], stocked["item"], stocked["person"])
    assert client.post(reverse("inventory:post", args=[draft.pk])).status_code == 403
    card = AssetUnit.objects.get(item=stocked["card"])
    r = client.post(
        reverse("inventory:card_issue", args=[card.pk]),
        {"holder": stocked["person"].pk, "expected_return_at": "2030-01-01T10:00"},
    )
    assert r.status_code == 403
    draft.refresh_from_db()
    assert draft.status == DocStatus.DRAFT


def test_manager_cannot_edit_someone_elses_draft(client, make_user, stocked):
    other = make_user(MANAGER)
    draft = issue(stocked["mgr"], stocked["item"], stocked["person"])
    client.force_login(other)
    assert client.post(reverse("inventory:post", args=[draft.pk])).status_code == 403


def test_opening_balance_only_for_super_admin(client, make_user):
    client.force_login(make_user(MANAGER))
    assert client.get(reverse("inventory:create", args=["OPN"])).status_code == 403
    client.force_login(make_user(SUPER))
    assert client.get(reverse("inventory:create", args=["OPN"])).status_code == 200


def test_full_issue_flow_over_http(client, make_user, stocked):
    mgr = make_user(MANAGER)
    client.force_login(mgr)
    key = str(uuid.uuid4())
    payload = {
        "idempotency_key": key,
        "doc_date": timezone.localdate().isoformat(),
        "issue_kind": "PERMANENT",
        "holder": stocked["person"].pk,
    }
    r1 = client.post(reverse("inventory:create", args=["ISS"]), payload)
    r2 = client.post(reverse("inventory:create", args=["ISS"]), payload)  # double click
    assert r1.status_code == 302 and r1.url == r2.url
    doc = StockDocument.objects.get(idempotency_key=key)
    opts = client.get(reverse("inventory:api_options"), {"doc": doc.pk, "ref": f"item:{stocked['item'].pk}"}).json()
    assert opts["sources"][0]["value"] == "IN_HAND||" and opts["targets"][0]["value"] == Status.ISSUED
    client.post(
        reverse("inventory:line_add", args=[doc.pk]),
        {"ref": f"item:{stocked['item'].pk}", "source": "IN_HAND||", "to_status": Status.ISSUED, "qty": 2},
    )
    assert client.get(reverse("inventory:review", args=[doc.pk])).status_code == 200
    client.post(reverse("inventory:post", args=[doc.pk]))
    client.post(reverse("inventory:post", args=[doc.pk]))  # refresh: harmless
    doc.refresh_from_db()
    assert doc.status == DocStatus.POSTED
    assert qty(stocked["item"], Status.ISSUED, stocked["person"]) == 3


def test_search_finds_items_and_serials(client, make_user, stocked):
    client.force_login(make_user(MANAGER))
    res = client.get(reverse("inventory:api_search"), {"q": "z1"}).json()["results"]
    assert any(r["ref"] == f"unit:{stocked['unit'].pk}" for r in res)
    res = client.get(reverse("inventory:api_search"), {"q": "Batt"}).json()["results"]
    assert any(r["ref"] == f"item:{stocked['item'].pk}" for r in res)


def test_memory_card_one_click_issue_and_return(client, make_user, stocked):
    client.force_login(make_user(MANAGER))
    card = AssetUnit.objects.get(item=stocked["card"])
    ret = (timezone.localtime() + timedelta(hours=8)).strftime("%Y-%m-%dT%H:%M")
    client.post(
        reverse("inventory:card_issue", args=[card.pk]), {"holder": stocked["person"].pk, "expected_return_at": ret}
    )
    card.refresh_from_db()
    assert card.status == Status.ISSUED and card.holder == stocked["person"]
    client.post(reverse("inventory:card_return", args=[card.pk]), {"to_status": "IN_HAND"})
    card.refresh_from_db()
    assert card.status == Status.IN_HAND and card.holder is None


def test_overdue_list_shows_late_temporary_issue(client, make_user, stocked):
    mgr = stocked["mgr"]
    doc = issue(
        mgr,
        stocked["item"],
        stocked["person"],
        kind="TEMPORARY",
        expected_return_at=timezone.now() + timedelta(minutes=1),
    )
    doc = posting.post(doc.pk, mgr)
    StockDocument.objects.filter(pk=doc.pk).update(expected_return_at=timezone.now() - timedelta(hours=3))
    client.force_login(make_user(MGMT))
    body = client.get(reverse("inventory:overdue")).content.decode()
    assert doc.doc_no in body


def test_exit_clearance_blocks_marking_left(client, make_user, stocked):
    admin = make_user(SUPER)
    client.force_login(admin)
    person = stocked["person"]
    client.post(reverse("masterdata:person_left", args=[person.pk]), {"reason": "Resigned"})
    person.refresh_from_db()
    assert person.employment_status == "ACTIVE"
    client.post(
        reverse("masterdata:person_left", args=[person.pk]), {"reason": "Resigned, items to follow", "override": "1"}
    )
    person.refresh_from_db()
    assert person.employment_status == "LEFT"
    assert AuditLog.objects.filter(action="PERSON_LEFT", reason__startswith="Resigned").exists()


def test_manager_proposes_item_admin_activates(client, make_user):
    mgr, admin = make_user(MANAGER), make_user(SUPER)
    client.force_login(mgr)
    cat, uom = Category.objects.get(code="C"), UnitOfMeasure.objects.get(code="PCS")
    client.post(
        reverse("masterdata:create", args=["items"]),
        {
            "name": "Rode Wireless GO",
            "category": cat.pk,
            "uom": uom.pk,
            "tracking": "SERIAL",
            "min_stock": 0,
            "summary_row_order": 0,
        },
    )
    item = Item.objects.get(name="Rode Wireless GO")
    assert not item.is_active and item.proposed_by == mgr and item.item_code.startswith("MIC-")
    assert client.post(reverse("masterdata:toggle", args=["items", item.pk])).status_code == 403
    client.force_login(admin)
    client.post(reverse("masterdata:toggle", args=["items", item.pk]))
    item.refresh_from_db()
    assert item.is_active
    assert (
        AuditLog.objects.filter(action="ITEM_PROPOSE").exists()
        and AuditLog.objects.filter(action="ITEM_ACTIVATE").exists()
    )


def test_proposed_item_cannot_be_received(make_user):
    from apps.inventory import documents
    from apps.inventory.constants import DocType
    from apps.inventory.rules import RuleError

    mgr = make_user(MANAGER)
    item = make_item(is_active=False)
    doc = documents.create_draft(DocType.GRN, mgr)
    with pytest.raises(RuleError, match="not active"):
        documents.add_line(doc, mgr, item=item, to_status=Status.IN_HAND, qty=1)


def test_master_data_edit_is_audited(client, make_user):
    admin = make_user(SUPER)
    client.force_login(admin)
    client.post(reverse("masterdata:create", args=["departments"]), {"name": "News"})
    from apps.masterdata.models import Department

    dept = Department.objects.get(name="News")
    client.post(reverse("masterdata:edit", args=["departments", dept.pk]), {"name": "News Room"})
    entry = AuditLog.objects.get(action="DEPARTMENT_UPDATE")
    assert entry.before == {"name": "News"} and entry.after == {"name": "News Room"}


def test_attachments_type_checked_and_downloadable(client, make_user, stocked, settings, tmp_path):
    settings.PRIVATE_MEDIA_ROOT = tmp_path
    client.force_login(make_user(MANAGER))
    doc = stocked["doc"]
    fake = SimpleUploadedFile("invoice.pdf", b"MZ this is really an exe", content_type="application/pdf")
    client.post(reverse("inventory:attach", args=[doc.pk]), {"file": fake})
    assert not Attachment.objects.exists()
    pdf = SimpleUploadedFile("invoice.pdf", b"%PDF-1.4 test", content_type="application/pdf")
    client.post(reverse("inventory:attach", args=[doc.pk]), {"file": pdf})
    att = Attachment.objects.get()
    assert att.stored_name != "invoice.pdf" and (tmp_path / "attachments" / att.stored_name).exists()
    r = client.get(reverse("inventory:attachment", args=[att.pk]))
    assert r.status_code == 200 and b"".join(r.streaming_content).startswith(b"%PDF")


def test_stock_count_creates_adjustment_and_missing_incident(client, make_user, stocked):
    mgr = make_user(MANAGER)
    client.force_login(mgr)
    cat = stocked["item"].category  # category A: Battery (qty) and Sony Z200 (serial)
    client.post(reverse("inventory:count_open"), {"category": cat.pk})
    count = StockCount.objects.get()
    data = {}
    for ln in count.lines.all():
        if ln.unit_id:
            data[f"c_{ln.pk}"] = 0  # camera not found
        elif ln.status == Status.IN_HAND:
            data[f"c_{ln.pk}"] = ln.expected - 1  # one battery short
        else:
            data[f"c_{ln.pk}"] = ln.expected
    data["close"] = "1"
    client.post(reverse("inventory:count", args=[count.pk]), data)
    count.refresh_from_db()
    assert count.state == "CLOSED"
    assert count.adjustment.lines.get().from_status == Status.IN_HAND
    assert count.incident.lines.get().unit == stocked["unit"]


def test_approval_flow_over_http(client, make_user, stocked):
    mgr, agm = make_user(MANAGER), make_user(MGMT, perm_approver=True)
    from apps.inventory import documents
    from apps.inventory.constants import DocType

    adj = documents.create_draft(DocType.ADJ, mgr, reason_code="COUNT", reason_text="Found one more")
    documents.add_line(adj, mgr, item=stocked["item"], source="", to_status=Status.STOCK, qty=1)
    client.force_login(mgr)
    client.post(reverse("inventory:submit", args=[adj.pk]))
    adj.refresh_from_db()
    assert adj.status == DocStatus.SUBMITTED
    assert client.post(reverse("inventory:approve", args=[adj.pk])).status_code == 403  # no approver flag
    client.force_login(agm)
    assert client.get(reverse("inventory:approvals")).status_code == 200
    client.post(reverse("inventory:approve", args=[adj.pk]), {"comment": "Checked"})
    adj.refresh_from_db()
    assert adj.status == DocStatus.POSTED and adj.approved_by == agm
    assert qty(stocked["item"], Status.STOCK) == 1


def test_creator_cannot_approve_own_document(make_user, stocked):
    from apps.approvals import services as approvals
    from apps.inventory import documents
    from apps.inventory.constants import DocType
    from apps.inventory.rules import RuleError

    admin = make_user(SUPER)  # Super Admin has the approve capability
    adj = documents.create_draft(DocType.ADJ, admin, reason_code="OTHER", reason_text="x")
    documents.add_line(adj, admin, item=stocked["item"], source="", to_status=Status.STOCK, qty=1)
    approvals.submit(adj, admin)
    with pytest.raises(RuleError, match="you created"):
        approvals.approve(adj, admin)


def test_reversal_over_http_requires_permission(client, make_user, stocked):
    client.force_login(make_user(MANAGER))  # no reversal flag
    assert client.post(reverse("inventory:reverse", args=[stocked["doc"].pk]), {"reason": "x"}).status_code == 403
    client.force_login(make_user(SUPER))
    r = client.post(reverse("inventory:reverse", args=[stocked["doc"].pk]), {"reason": "Wrong person"})
    rev = StockDocument.objects.get(doc_type="REV")
    assert r.url == reverse("inventory:document", args=[rev.pk])


def test_person_with_holdings_cannot_be_deactivated(client, make_user, stocked):
    client.force_login(make_user(SUPER))
    client.post(reverse("masterdata:toggle", args=["people", stocked["person"].pk]))
    assert Person.objects.get(pk=stocked["person"].pk).is_active
