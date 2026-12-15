"""T-PERM: every URL × every role (task 5.4).

Each named route is listed below with the HTTP method to try and the roles that
may get past its permission checks. A role not listed must get 403 (anonymous
users are sent to the sign-in page). A role that is listed must not get 403 or a
server error. A route missing from the table fails the test, so every new page
has to be classified before it can be merged.
"""

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import URLPattern, URLResolver, get_resolver, reverse

from apps.accounts.models import Role
from apps.audit.services import record
from apps.imports.models import ImportBatch
from apps.inventory import attachments, counts, documents
from apps.inventory.constants import DocType
from apps.legacy.models import LegacyRecord, LegacySnapshot
from apps.masterdata.models import AssetUnit, Vendor

from .inventory_helpers import make_item, make_person, receive

pytestmark = pytest.mark.django_db

ANON, SUPER, MANAGER, MGMT, AGM = "anon", "super", "manager", "mgmt", "agm"
SIGNED_IN = {SUPER, MANAGER, MGMT, AGM}
OPERATE = {SUPER, MANAGER}
ONLY_SUPER = {SUPER}
APPROVERS = {SUPER, AGM}
AUDIT_ALL = {SUPER, MGMT, AGM}
PUBLIC = SIGNED_IN | {ANON}

# name: (method, args-builder key, allowed roles)
MATRIX = {
    # core
    "core:dashboard": ("get", None, SIGNED_IN),
    "core:session_ping": ("get", None, PUBLIC),
    "core:health": ("get", None, ONLY_SUPER),
    "core:health_run": ("post", "check_kind", ONLY_SUPER),
    # accounts
    "accounts:login": ("get", None, PUBLIC),
    "accounts:logout": ("post", None, PUBLIC),
    "accounts:password_change": ("get", None, SIGNED_IN),
    "accounts:user_list": ("get", None, ONLY_SUPER),
    "accounts:user_create": ("get", None, ONLY_SUPER),
    "accounts:user_edit": ("get", "spare_user", ONLY_SUPER),
    "accounts:user_set_password": ("get", "spare_user", ONLY_SUPER),
    "accounts:user_toggle_active": ("post", "spare_user", ONLY_SUPER),
    # audit
    "audit:list": ("get", None, SIGNED_IN),
    "audit:entry": ("get", "own_audit_entry", SIGNED_IN),
    "audit:export": ("get", None, SIGNED_IN),
    "audit:activity": ("get", None, AUDIT_ALL),
    # approvals
    "approvals:switches": ("get", None, ONLY_SUPER),
    "approvals:switch_set": ("post", None, ONLY_SUPER),
    # inventory – reading
    "inventory:summary": ("get", None, SIGNED_IN),
    "inventory:documents": ("get", None, SIGNED_IN),
    "inventory:document": ("get", "doc", SIGNED_IN),
    "inventory:print": ("get", "doc", SIGNED_IN),
    "inventory:attachment": ("get", "attachment", SIGNED_IN),
    "inventory:api_search": ("get", None, SIGNED_IN),
    "inventory:api_options": ("get", None, SIGNED_IN),
    "inventory:item": ("get", "item", SIGNED_IN),
    "inventory:unit": ("get", "unit", SIGNED_IN),
    "inventory:person": ("get", "person", SIGNED_IN),
    "inventory:overdue": ("get", None, SIGNED_IN),
    "inventory:cards": ("get", None, SIGNED_IN),
    "inventory:counts": ("get", None, SIGNED_IN),
    "inventory:count": ("get", "count", SIGNED_IN),
    "inventory:approvals": ("get", None, APPROVERS),
    # inventory – changing (the draft belongs to the manager; Super Admin may edit any draft)
    "inventory:create": ("get", "doc_type", OPERATE),
    "inventory:header": ("post", "doc", OPERATE),
    "inventory:line_add": ("post", "doc", OPERATE),
    "inventory:line_paste": ("post", "doc", OPERATE),
    "inventory:line_returns": ("post", "doc", OPERATE),
    "inventory:line_remove": ("post", "doc_line", OPERATE),
    "inventory:review": ("get", "doc", OPERATE),
    "inventory:post": ("post", "doc", OPERATE),
    "inventory:submit": ("post", "doc", OPERATE),
    "inventory:cancel": ("post", "doc", OPERATE),
    "inventory:reverse": ("post", "doc", ONLY_SUPER),
    "inventory:approve": ("post", "doc", APPROVERS),
    "inventory:reject": ("post", "doc", APPROVERS),
    "inventory:attach": ("post", "doc", OPERATE),
    "inventory:card_issue": ("post", "unit_id", OPERATE),
    "inventory:card_return": ("post", "unit_id", OPERATE),
    "inventory:count_open": ("post", None, OPERATE),
    # master data
    "masterdata:list": ("get", "kind", SIGNED_IN),
    "masterdata:create": ("get", "kind", OPERATE),  # managers may propose
    "masterdata:edit": ("get", "kind_pk", ONLY_SUPER),
    "masterdata:toggle": ("post", "kind_pk", ONLY_SUPER),
    "masterdata:person_left": ("post", "person", ONLY_SUPER),
    "masterdata:unit_edit": ("get", "unit", ONLY_SUPER),
    # reports (cost columns are hidden inside the page, see test_reports)
    "reports:index": ("get", None, SIGNED_IN),
    "reports:report": ("get", "report_code", SIGNED_IN),
    "reports:memory_cards": ("get", None, SIGNED_IN),
    # imports (the test manager has no import flag; see test_imports for one that has)
    "imports:index": ("get", None, ONLY_SUPER),
    "imports:template": ("get", "import_kind", ONLY_SUPER),
    "imports:upload": ("post", "import_kind", ONLY_SUPER),
    "imports:batch": ("get", "batch", ONLY_SUPER),
    "imports:confirm": ("post", "batch", ONLY_SUPER),
    "imports:discard": ("post", "batch", ONLY_SUPER),
    # backups (no download route exists)
    "backups:index": ("get", None, ONLY_SUPER),
    "backups:run": ("post", None, ONLY_SUPER),
    # old Excel history (read-only)
    "legacy:history": ("get", None, SIGNED_IN),
    "legacy:record": ("get", "legacy_record", SIGNED_IN),
    "legacy:snapshots": ("get", None, SIGNED_IN),
    "legacy:snapshot": ("get", "legacy_snapshot", SIGNED_IN),
}


def _route_names(resolver=None, ns=""):
    resolver = resolver or get_resolver()
    for p in resolver.url_patterns:
        if isinstance(p, URLResolver):
            yield from _route_names(p, f"{ns}{p.namespace}:" if p.namespace else ns)
        elif isinstance(p, URLPattern) and p.name:
            yield f"{ns}{p.name}"


def test_every_route_is_classified():
    missing = sorted(set(_route_names()) - set(MATRIX))
    assert not missing, f"Add these routes to the permission matrix: {missing}"


@pytest.fixture
def world(make_user, settings, tmp_path):
    settings.PRIVATE_MEDIA_ROOT = tmp_path
    users = {
        SUPER: make_user(Role.SUPER_ADMIN, username="m_super"),
        MANAGER: make_user(Role.STORE_MANAGER, username="m_manager"),
        MGMT: make_user(Role.MANAGEMENT, username="m_mgmt"),
        AGM: make_user(Role.MANAGEMENT, username="m_agm", perm_approver=True),
    }
    mgr = users[MANAGER]
    item = make_item(serial=True, category="G", name="Card")
    receive(mgr, item, serials=["MX1"])
    unit = AssetUnit.objects.get(item=item)
    person = make_person(name="Matrix Person")
    qty_item = make_item(name="Matrix battery")
    receive(mgr, qty_item, n=3)
    doc = documents.create_draft(DocType.ISS, mgr, issue_kind="PERMANENT", holder=person)
    line = documents.add_line(doc, mgr, item=qty_item, source="IN_HAND||", to_status="ISSUED", qty=1)
    att = attachments.save_upload(doc, SimpleUploadedFile("a.pdf", b"%PDF-1.4 x", content_type="application/pdf"), mgr)
    count = counts.open_count(item.category, mgr)
    vendor = Vendor.objects.create(name="Matrix vendor")
    entry = record(action="TEST", module="test", user=mgr)
    spare = make_user(Role.STORE_MANAGER, username="m_spare")
    batch = ImportBatch.objects.create(
        kind="VENDORS", file_name="v.xlsx", sha256="0" * 64, rows=[], created_by=users[SUPER]
    )
    old = LegacyRecord.objects.create(kind="RECEIPT", item_text="Old cam", source_ref="f › s › row 2", raw={})
    snap = LegacySnapshot.objects.create(kind="DAILY_SUMMARY", source_ref="f › s", data={"rows": []})
    args = {
        None: [],
        "check_kind": ["AUDIT_CHAIN"],
        "spare_user": [spare.pk],
        "own_audit_entry": [entry.pk],
        "doc": [doc.pk],
        "doc_line": [doc.pk, line.pk],
        "attachment": [att.pk],
        "item": [item.pk],
        "unit": [unit.pk],
        "unit_id": [unit.pk],
        "person": [person.pk],
        "count": [count.pk],
        "doc_type": ["ISS"],
        "kind": ["vendors"],
        "kind_pk": ["vendors", vendor.pk],
        "report_code": ["RPT-02"],
        "import_kind": ["VENDORS"],
        "batch": [batch.pk],
        "legacy_record": [old.pk],
        "legacy_snapshot": [snap.pk],
    }
    return users, args


@pytest.mark.parametrize("role", [ANON, SUPER, MANAGER, MGMT, AGM])
def test_url_role_matrix(client, world, role):
    users, args = world
    if role != ANON:
        client.force_login(users[role])
    problems = []
    for name, (method, key, allowed) in MATRIX.items():
        if name == "accounts:logout":
            continue  # would end this session; covered in test_auth
        url = reverse(name, args=args[key])
        response = getattr(client, method)(url)
        status = response.status_code
        if role in allowed:
            if status == 403 or status >= 500:
                problems.append(f"{name}: {role} should be allowed, got {status}")
        elif role == ANON:
            if not (status == 302 and "/accounts/login/" in response.url):
                problems.append(f"{name}: anonymous should go to sign-in, got {status}")
        elif status != 403:
            problems.append(f"{name}: {role} should get 403, got {status}")
    assert not problems, "\n".join(problems)
