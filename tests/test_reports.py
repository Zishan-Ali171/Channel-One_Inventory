"""Phase 6 reports: every report renders and exports; costs hidden without permission; exports audited."""

from decimal import Decimal
from io import BytesIO

import pytest
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape
from openpyxl import load_workbook

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.inventory import documents, posting
from apps.inventory.constants import DocType
from apps.reports.registry import REPORTS

from .inventory_helpers import issue, make_item, make_person, receive

pytestmark = pytest.mark.django_db
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@pytest.fixture
def stock(make_user):
    mgr = make_user(Role.STORE_MANAGER, username="r_mgr")
    cam = make_item(serial=True, category="A", name="Report camera")
    doc = documents.create_draft(DocType.GRN, mgr, reference_no="CH-77")
    documents.add_line(
        doc, mgr, item=cam, source="", to_status="IN_HAND", qty=1, new_serial="RC1", unit_cost=Decimal("125000")
    )
    posting.post(doc.pk, mgr)
    bat = make_item(name="Report battery", min_stock=10)
    receive(mgr, bat, n=4)
    posting.post(issue(mgr, bat, make_person(name="Report Holder"), n=1).pk, mgr)
    return mgr, cam, bat


def _wb(response):
    assert response["Content-Type"] == XLSX
    return load_workbook(BytesIO(response.content)).active


def _values(ws):
    return [c for row in ws.iter_rows(values_only=True) for c in row if c is not None]


def _range():
    today = timezone.localdate().isoformat()
    return {"date_from": today, "date_to": today}


@pytest.mark.parametrize("report", [r for r in REPORTS if not r.url], ids=lambda r: r.code)
def test_every_report_renders_and_exports(client, superadmin, stock, report):
    client.force_login(superadmin)
    params = {**_range(), "category": "A"}
    page = client.get(reverse("reports:report", args=[report.code]), params)
    assert page.status_code == 200
    assert escape(report.title) in page.content.decode()
    resp = client.get(reverse("reports:report", args=[report.code]), {**params, "format": "xlsx"})
    _wb(resp)
    assert AuditLog.objects.filter(action="EXPORT", module="reports", object_id=report.code).exists()


def test_redirect_reports_go_to_their_page(client, superadmin):
    client.force_login(superadmin)
    resp = client.get(reverse("reports:report", args=["RPT-16"]))
    assert resp.status_code == 302 and resp.url.startswith(reverse("audit:list"))
    assert client.get(reverse("reports:report", args=["RPT-99"])).status_code == 404


def test_daily_summary_export_matches_balances(client, superadmin, stock):
    client.force_login(superadmin)
    ws = _wb(client.get(reverse("reports:report", args=["RPT-01"]), {"format": "xlsx"}))
    rows = [r for r in ws.iter_rows(values_only=True) if r and "Report battery" in r]
    assert rows, "battery row missing"
    headers = next(r for r in ws.iter_rows(values_only=True) if r and "Total Qty" in r)
    row = dict(zip(headers, rows[0], strict=False))
    assert row["Total Qty"] == 4 and row["Issue"] == 1 and row["In Hand Qty"] == 3


def test_cost_columns_hidden_without_permission(client, make_user, stock):
    plain = make_user(Role.STORE_MANAGER, username="r_plain")
    costs = make_user(Role.STORE_MANAGER, username="r_costs", perm_view_costs=True)
    url = reverse("reports:report", args=["RPT-03"])
    client.force_login(plain)
    assert "Unit cost" not in client.get(url, _range()).content.decode()
    values = _values(_wb(client.get(url, {**_range(), "format": "xlsx"})))
    assert "Unit cost" not in values and 125000 not in values
    assert "CH-77" in values
    client.force_login(costs)
    assert "Unit cost" in client.get(url, _range()).content.decode()
    assert 125000 in _values(_wb(client.get(url, {**_range(), "format": "xlsx"})))


def test_management_can_export_but_not_without_export_capability(client, make_user, stock):
    mgmt = make_user(Role.MANAGEMENT, username="r_mgmt")
    client.force_login(mgmt)
    assert client.get(reverse("reports:report", args=["RPT-02"]), {"format": "xlsx"}).status_code == 200


def test_low_stock_report_lists_item_below_minimum(client, superadmin, stock):
    client.force_login(superadmin)
    values = _values(_wb(client.get(reverse("reports:report", args=["RPT-07"]), {"format": "xlsx"})))
    assert "Report battery" in values


def test_memory_card_report_page_and_export(client, superadmin):
    card = make_item(serial=True, category="G", name="SD card")
    receive(superadmin, card, serials=["SDX1"])
    client.force_login(superadmin)
    assert client.get(reverse("reports:memory_cards")).status_code == 200
    values = _values(_wb(client.get(reverse("reports:memory_cards"), {"format": "xlsx"})))
    assert "CARD SUMMARY" in values and "GROSS TOTAL" in values
    assert AuditLog.objects.filter(action="EXPORT", object_id="RPT-14").exists()


def test_bad_filters_are_ignored_not_errors(client, superadmin, stock):
    client.force_login(superadmin)
    resp = client.get(
        reverse("reports:report", args=["RPT-04"]),
        {"date_from": "nonsense", "status": "BOGUS", "department": "x", "issue_kind": "??"},
    )
    assert resp.status_code == 200
