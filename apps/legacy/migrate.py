"""Excel migration (Phase 1 plan, section H).

`run(archive, apply=False)` always writes the review workbooks into a new folder
inside the archive (never into the project, never next to the originals):

  exceptions.xlsx        every problem found, with file › sheet › row
  catalog-mapping.xlsx   items from the latest Daily Summary, in the Items import layout
  opening-balance.xlsx   quantities from the latest Daily Summary, in the Opening import layout
  serial-units.xlsx      serial numbers from Daily Equipment Details
  summary.txt            counts

With `apply=True` it also stores the old daily sheets (LegacySnapshot) and the
register rows (LegacyRecord). Loading twice is safe: rows already loaded (same
file › sheet › row) are skipped, never overwritten. Stock balances are never
touched: they come only from the posted Opening balance.
"""

from collections import Counter
from datetime import datetime
from pathlib import Path

from django.db import transaction
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Font

from apps.audit.services import record
from apps.masterdata.models import Item, Person

from .archive import verify_archive
from .models import LegacyRecord, LegacySnapshot
from .readers import latest_summary, read_archive

STATUS_COLUMNS = [  # Daily Summary column → Opening import status word
    ("in_hand", "In Hand"),
    ("stock", "Stock"),
    ("mnt", "MNT"),
    ("missing", "Missing"),
    ("damage", "Damage"),
]
HELD_COLUMNS = [("issue", "Issue"), ("correspondent", "Correspondent"), ("out_station", "Out Station")]


class MigrationError(Exception):
    pass


def _sheet(wb, title, headers, rows, first=False):
    ws = wb.active if first else wb.create_sheet()
    ws.title = title[:31]
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in rows:
        # Text that Excel would read as a formula gets a leading quote; empty cells stay empty.
        ws.append([("'" + v) if isinstance(v, str) and v and v[0] in "=+-@" else v for v in r])
    for idx, h in enumerate(headers, start=1):
        ws.column_dimensions[ws.cell(row=1, column=idx).column_letter].width = max(12, min(60, len(str(h)) + 8))
    ws.freeze_panes = "A2"
    return ws


def _guess_tracking(name, serial_names):
    n = name.lower()
    return "Serial" if any(n and (n in s or s in n) for s in serial_names) else "Quantity"


def write_outputs(result, out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=False)
    # exceptions
    wb = Workbook()
    _sheet(
        wb,
        "Exceptions",
        ["Where (file › sheet › row)", "Problem", "Value"],
        [(i.ref, i.problem, i.value) for i in result.issues],
        first=True,
    )
    counts = Counter(i.problem.split("'")[0].split(":")[0][:60] for i in result.issues)
    _sheet(wb, "Counts", ["Problem", "Times"], counts.most_common())
    wb.save(out_dir / "exceptions.xlsx")

    latest = latest_summary(result)
    serial_names = {u.get("sheet", "").lower() for u in result.units}
    active = {i.name.lower(): i for i in Item.objects.filter(is_active=True)}
    catalog, opening, allocate = [], [], []
    if latest:
        for r in latest["data"]["rows"]:
            existing = active.get(r["description"].lower())
            catalog.append(
                [
                    existing.item_code if existing else "",
                    r["description"],
                    r["category"],
                    "",
                    "",
                    "PCS",
                    _guess_tracking(r["description"], serial_names),
                    "",
                    "",
                    "",
                    r["sl"],
                    # Item remarks show on every Daily Summary, so no import note here (UAT finding);
                    # the import batch already records the source file.
                    "Already in the catalogue" if existing else "",
                ]
            )
            code = existing.item_code if existing else ""
            for key, word in STATUS_COLUMNS:
                q = r.get(key)
                if isinstance(q, int) and q > 0:
                    opening.append(
                        [code, word, q, "", "", "", "", "", "", f"{r['description']} (Daily Summary row {r['row']})"]
                    )
            held = {word: r.get(key) for key, word in HELD_COLUMNS if isinstance(r.get(key), int) and r.get(key) > 0}
            if held:
                allocate.append(
                    [code, r["description"], *(held.get(w, 0) for _k, w in HELD_COLUMNS), r.get("out_location", "")]
                )
    wb = Workbook()
    _sheet(
        wb,
        "Data",
        [
            "Item code",
            "Name",
            "Category",
            "Brand",
            "Model",
            "Unit",
            "Tracking",
            "Min stock",
            "Max stock",
            "Warranty months",
            "Row order",
            "Remarks",
        ],
        catalog,
        first=True,
    )
    wb.save(out_dir / "catalog-mapping.xlsx")
    wb = Workbook()
    _sheet(
        wb,
        "Data",
        [
            "Item code",
            "Status",
            "Qty",
            "Serial",
            "Unit label",
            "Asset tag",
            "Holder",
            "District",
            "Unit cost",
            "Remarks",
        ],
        opening,
        first=True,
    )
    _sheet(
        wb,
        "Held - needs holders",
        ["Item code", "Item", "Issue", "Correspondent", "Out Station", "Out Station location"],
        allocate,
    )
    wb.save(out_dir / "opening-balance.xlsx")
    wb = Workbook()
    _sheet(
        wb,
        "Units",
        [
            "Model sheet",
            "Description",
            "Model",
            "Serial",
            "Qty",
            "Purchase date",
            "Location",
            "Vendor",
            "In store",
            "Remarks",
            "Source",
        ],
        [
            (
                u.get("sheet"),
                u.get("item"),
                u.get("model"),
                u.get("serial"),
                u.get("qty"),
                u.get("date"),
                u.get("location"),
                u.get("vendor"),
                u.get("in_store", ""),
                u.get("remarks"),
                u["source_ref"],
            )
            for u in result.units
        ],
        first=True,
    )
    wb.save(out_dir / "serial-units.xlsx")
    return latest


def _matchers():
    items = {}
    for i in Item.objects.filter(is_active=True):
        items.setdefault(i.name.lower(), i)
        if i.model:
            items.setdefault(i.model.lower(), i)
    people = {}
    for p in Person.objects.filter(is_active=True):
        people.setdefault(p.name.lower(), []).append(p)
    return items, {k: v[0] for k, v in people.items() if len(v) == 1}


def apply_result(result):
    """Store snapshots and records. Returns counts. Existing source refs are skipped."""
    existing_snaps = set(LegacySnapshot.objects.values_list("source_ref", flat=True))
    existing_recs = set(LegacyRecord.objects.values_list("source_ref", flat=True))
    items, people = _matchers()
    snaps = [
        LegacySnapshot(kind=s["kind"], snapshot_date=s["date"], source_ref=s["ref"][:250], data=_jsonable(s["data"]))
        for s in result.snapshots
        if s["ref"][:250] not in existing_snaps
    ]
    recs = []
    for r in result.records:
        if r["source_ref"] in existing_recs:
            continue
        rec = LegacyRecord(**r)
        rec.raw = _jsonable(r["raw"])
        rec.matched_item = items.get(r["item_text"].lower()) or items.get(r["model_text"].lower())
        rec.matched_person = people.get(r["person_text"].lower())
        recs.append(rec)
    with transaction.atomic():
        LegacySnapshot.objects.bulk_create(snaps, batch_size=200)
        LegacyRecord.objects.bulk_create(recs, batch_size=500)
    return {
        "snapshots_added": len(snaps),
        "records_added": len(recs),
        "snapshots_skipped": len(result.snapshots) - len(snaps),
        "records_skipped": len(result.records) - len(recs),
        "records_matched_item": sum(1 for r in recs if r.matched_item_id),
        "records_matched_person": sum(1 for r in recs if r.matched_person_id),
    }


def _jsonable(v):
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_jsonable(x) for x in v]
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return v


def run(archive, *, apply=False, user=None, today=None):
    archive = Path(archive)
    if not (archive / "MANIFEST.json").is_file():
        raise MigrationError(f"{archive} is not an archive made by legacy_archive (no MANIFEST.json).")
    problems = verify_archive(archive)
    if problems:
        raise MigrationError("The archive failed its check: " + "; ".join(problems[:5]))
    result = read_archive(archive, today=today)
    base = f"migration-{timezone.localtime():%Y%m%d-%H%M%S}{'-applied' if apply else '-dryrun'}"
    out_dir, n = archive / base, 1
    while out_dir.exists():
        n += 1
        out_dir = archive / f"{base}-{n}"
    latest = write_outputs(result, out_dir)
    counts = {
        "snapshots_read": len(result.snapshots),
        "records_read": len(result.records),
        "serial_units_read": len(result.units),
        "problems": len(result.issues),
        "latest_daily_summary": latest["ref"] if latest else None,
    }
    if apply:
        counts.update(apply_result(result))
    lines = [
        f"Excel migration {'(APPLIED)' if apply else '(dry run: nothing saved)'} – {datetime.now():%d-%m-%Y %H:%M}",
        f"Archive: {archive}",
        "",
    ] + [f"{k.replace('_', ' ')}: {v}" for k, v in counts.items()]
    (out_dir / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    record(
        action="LEGACY_LOAD" if apply else "LEGACY_DRY_RUN",
        module="legacy",
        user=user,
        username=None if user else "system",
        object_type="archive",
        object_repr=archive.name,
        after={k: v for k, v in counts.items()},
    )
    return out_dir, counts
