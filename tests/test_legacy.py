"""Phase 6 Excel migration, on small synthetic workbooks (never the real files)."""

import stat
from datetime import date, datetime
from pathlib import Path

import pytest
from django.urls import reverse
from openpyxl import Workbook

from apps.audit.models import AuditLog
from apps.inventory.models import StockPosition
from apps.legacy import readers
from apps.legacy.archive import create_archive
from apps.legacy.migrate import MigrationError, run
from apps.legacy.models import LegacyRecord, LegacySnapshot

from .inventory_helpers import make_item

TODAY = date(2026, 12, 15)


def _save(path: Path, sheets):
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    wb.remove(wb.active)
    for title, rows in sheets.items():
        ws = wb.create_sheet(title)
        for r in rows:
            ws.append(r)
    wb.save(path)


def _summary_sheet(issue=1, total=5):
    return [
        ["ONE ENTERTAINMENT LIMITED"],
        [],
        ["Date: 01-12-26 & Time:"],
        [
            "SL",
            "DESCRIPTION",
            "Total Qty",
            "Issue",
            "Correspondent",
            "Out Station",
            "Out Station Location",
            "Missing",
            "MNT/Servicing",
            "Stock",
            "Damage",
            "In Hand Qty",
            "Remarks",
        ],
        ["A", "CAMERA"],
        [1, "Test Camera Z", total, issue, 0, 0, "", 0, 0, 1, 0, 3, ""],
        [2, "Odd Lens", 2, 0, 0, 0, "", 0, 0, 0, 0, 1, ""],  # adds up to 1
        ["B", "TRIPOD"],
        [3, "Test Tripod", 4, 0, 1, 1, "Bogura", 0, 0, 0, 0, 2, ""],
    ]


@pytest.fixture
def source(tmp_path):
    src = tmp_path / "originals"
    _save(
        src / "Summary-2026" / "12 December-2026.xlsx",
        {"01-12-2026 ": _summary_sheet(), "02-12-2026": _summary_sheet(issue=2, total=6), "bad name": _summary_sheet()},
    )
    _save(
        src / "SD Memory Card Report-2026" / "12 December-2026.xlsx",
        {
            "01-12-2026": [
                ["DAILY MEMORY CARD REPORT"],
                [],
                ["REPORTER NAME", "CARD NO", "QTY", "ISSUE DATE", "STORAGE", "REMARKS"],
                ["Reporter One", "Card 1", 1, datetime(2026, 12, 1), "64GB", ""],
                ["Reporter Two", "Card 2", 1, "32-13-2026", "64GB", ""],
                [None, "Total", 2],
                [],
                [None, "CARD SUMMARY"],
                [None, "NEWS ISSUE", 2],
                [None, "STOCK", 5],
            ]
        },
    )
    _save(
        src / "Purchase Equipments" / "Equipment's Received Register.xlsx",
        {
            "2026": [
                [
                    "Date",
                    "Name of Item",
                    "Sub Category",
                    "Quantity",
                    "Model",
                    "Serial No",
                    "Vendor Name",
                    "Invoice No",
                    "Amount",
                ],
                [datetime(2026, 3, 1), "Test Camera Z", "", 2, "Z-9", "S1, S2", "Vendor X", "INV-1", 1000],
                [datetime(1899, 12, 30), "Cable", "", "1 box", "", "", "", "", ""],
                [None, None, None, None, None, None, None, None, None],
            ]
        },
    )
    _save(
        src / "Daily Issue & Return Summary" / "Daily Issue & Return Summary.xlsx",
        {
            "Issue & Return Fixed": [
                [],
                [],
                [],
                [],
                [],
                [
                    "S/N",
                    "Item Name",
                    "Model",
                    "Qty",
                    "Serial Number",
                    "Received Date",
                    "Received by",
                    "Designation",
                    "Department",
                    "Location",
                    "Returned by",
                    "Returned Date",
                    "Remarks",
                ],
                [1, "Test Tripod", "T1", 1, "", datetime(2026, 5, 2), "Staff A", "Cameraman", "News", "", "", None, ""],
                [2, "Mic", "", 1, "", datetime(2031, 1, 1), "", "", "", "", "", None, ""],
            ],
        },
    )
    _save(
        src / "Equipments Details" / "Daily Equipment Details.xlsx",
        {
            "Summary": [["x"]],
            "Camera Z": [
                ["S.No", "Description", "Model", "Serial Number", "Qty"],
                [1, "Camera", "Z", "DUP-1", 1],
                [2, "Camera", "Z", "DUP-1", 1],
            ],
        },
    )
    return src


@pytest.fixture
def archive(source, tmp_path):
    return create_archive(source, tmp_path / "archive")


def test_date_and_qty_parsing_never_guesses():
    assert readers.parse_date("05/03/2026", TODAY) == (date(2026, 3, 5), "")
    assert readers.parse_date(datetime(1899, 12, 30), TODAY)[1].startswith("zero date")
    assert "implausible" in readers.parse_date(datetime(2031, 1, 1), TODAY)[1]
    assert "not a date" in readers.parse_date("soon", TODAY)[1]
    assert readers.parse_qty("1 box") == (None, "1 box", "quantity written as text '1 box'")
    assert readers.parse_qty(3.0)[0] == 3


def test_sheet_dates():
    fm = (2026, 12)
    assert readers.sheet_day("01-12-2026 ", fm) == (date(2026, 12, 1), "")
    assert readers.sheet_day("09.12.2026", fm)[0] == date(2026, 12, 9)
    d, problem = readers.sheet_day("31-10-20026 (2)", (2026, 10))
    assert d == date(2026, 10, 31) and "mistyped year" in problem
    assert readers.sheet_day("bad name", fm)[0] is None


@pytest.mark.django_db
def test_dry_run_writes_review_files_and_saves_nothing(archive, source):
    before = {p: p.stat().st_mtime for p in source.rglob("*.xlsx")}
    out, counts = run(archive, today=TODAY)
    assert {p.name for p in out.iterdir()} == {
        "exceptions.xlsx",
        "catalog-mapping.xlsx",
        "opening-balance.xlsx",
        "serial-units.xlsx",
        "summary.txt",
    }
    assert out.parent == archive and "dryrun" in out.name
    assert not LegacyRecord.objects.exists() and not LegacySnapshot.objects.exists()
    assert {p: p.stat().st_mtime for p in source.rglob("*.xlsx")} == before, "originals must not change"
    assert counts["latest_daily_summary"].endswith("02-12-2026")
    assert AuditLog.objects.filter(action="LEGACY_DRY_RUN").exists()


@pytest.mark.django_db
def test_exceptions_are_reported(archive):
    result = readers.read_archive(archive, today=TODAY)
    problems = " | ".join(i.problem for i in result.issues)
    assert "columns add up to 1, Total Qty says 2" in problems
    assert "zero date" in problems
    assert "quantity written as text" in problems
    assert "implausible date" in problems
    assert "no recipient" in problems
    assert "serial DUP-1 appears 2 times" in problems
    assert "no recognisable date" in problems
    assert "not a date: '32-13-2026'" in problems


@pytest.mark.django_db
def test_opening_balance_workbook_uses_latest_sheet(archive):
    from openpyxl import load_workbook

    make_item(name="Test Camera Z")
    out, _ = run(archive, today=TODAY)
    wb = load_workbook(out / "opening-balance.xlsx")
    rows = list(wb["Data"].iter_rows(min_row=2, values_only=True))
    cam = [r for r in rows if r[9] and r[9].startswith("Test Camera Z")]
    assert {(r[1], r[2]) for r in cam} == {("In Hand", 3), ("Stock", 1)}
    assert cam[0][0], "existing item gets its code"
    held = list(wb["Held - needs holders"].iter_rows(min_row=2, values_only=True))
    assert any(r[1] == "Test Camera Z" and r[2] == 2 for r in held)
    catalog = list(load_workbook(out / "catalog-mapping.xlsx")["Data"].iter_rows(min_row=2, values_only=True))
    assert {r[1] for r in catalog} == {"Test Camera Z", "Odd Lens", "Test Tripod"}


@pytest.mark.django_db
def test_apply_stores_history_once_and_never_touches_stock(archive):
    tripod = make_item(name="Test Tripod")
    _out, counts = run(archive, apply=True, today=TODAY)
    assert counts["snapshots_added"] == LegacySnapshot.objects.count() > 0
    assert LegacyRecord.objects.count() == counts["records_added"] == 4
    rec = LegacyRecord.objects.get(item_text="Test Tripod")
    assert rec.matched_item == tripod and rec.kind == "ISSUE_FIXED" and rec.record_date == date(2026, 5, 2)
    cable = LegacyRecord.objects.get(item_text="Cable")
    assert cable.qty is None and cable.qty_text == "1 box" and cable.issues
    assert not StockPosition.objects.exists()
    _out, again = run(archive, apply=True, today=TODAY)
    assert again["records_added"] == 0 and again["records_skipped"] == 4
    assert LegacyRecord.objects.count() == 4


@pytest.mark.django_db
def test_tampered_archive_is_refused(archive):
    f = next(archive.rglob("*.xlsx"))
    f.chmod(stat.S_IWRITE | stat.S_IREAD)
    f.write_bytes(b"changed")
    with pytest.raises(MigrationError, match="changed"):
        run(archive, today=TODAY)
    with pytest.raises(MigrationError, match="MANIFEST"):
        run(archive.parent, today=TODAY)


@pytest.mark.django_db
def test_history_pages(client, superadmin, archive):
    run(archive, apply=True, today=TODAY)
    client.force_login(superadmin)
    page = client.get(reverse("legacy:history"), {"q": "tripod"}).content.decode()
    assert "Test Tripod" in page and "Cable" not in page
    assert "Cable" in client.get(reverse("legacy:history"), {"problems": "1"}).content.decode()
    rec = LegacyRecord.objects.get(item_text="Test Tripod")
    assert client.get(reverse("legacy:record", args=[rec.pk])).status_code == 200
    snap = LegacySnapshot.objects.filter(kind="DAILY_SUMMARY").first()
    assert "Test Camera Z" in client.get(reverse("legacy:snapshot", args=[snap.pk])).content.decode()
    card = LegacySnapshot.objects.get(kind="MEMORY_CARD")
    assert "Card 1" in client.get(reverse("legacy:snapshot", args=[card.pk])).content.decode()
    resp = client.get(reverse("legacy:history"), {"format": "xlsx"})
    assert resp.status_code == 200
    assert AuditLog.objects.filter(action="EXPORT", module="legacy").exists()


@pytest.mark.django_db
def test_commands(source, tmp_path):
    from io import StringIO

    from django.core.management import call_command
    from django.core.management.base import CommandError

    out = StringIO()
    call_command("legacy_archive", str(source), str(tmp_path / "arc"), stdout=out)
    arc = next((tmp_path / "arc").iterdir())
    call_command("legacy_archive", str(arc), "-", "--verify", stdout=out)
    assert "matches its manifest" in out.getvalue()
    call_command("legacy_load", str(arc), stdout=out)
    assert "Dry run" in out.getvalue() and not LegacyRecord.objects.exists()
    call_command("legacy_load", str(arc), "--apply", stdout=out)
    assert LegacyRecord.objects.exists()
    with pytest.raises(CommandError):
        call_command("legacy_load", str(tmp_path), stdout=out)
