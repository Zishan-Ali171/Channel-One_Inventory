"""Readers for the old Technical Store workbooks (layouts documented in the Phase 1 analysis, section B).

Pure functions over openpyxl worksheets: no database access, so they are easy to
test with small synthetic workbooks. Every value keeps a reference to its source
(file › sheet › row) and every oddity is reported, never silently fixed.
"""

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from pathlib import Path

from openpyxl import load_workbook

EARLIEST_PLAUSIBLE = date(2015, 1, 1)
CATEGORY_LETTERS = set("ABCDEFGHI")

SUMMARY_COLUMNS = [
    ("total", "Total Qty"),
    ("issue", "Issue"),
    ("correspondent", "Correspondent"),
    ("out_station", "Out Station"),
    ("out_location", "Out Station Location"),
    ("missing", "Missing"),
    ("mnt", "MNT/Servicing"),
    ("stock", "Stock"),
    ("damage", "Damage"),
    ("in_hand", "In Hand Qty"),
    ("remarks", "Remarks"),
]

# Register headers (lower-case, spaces collapsed) → field.
HEADER_ALIASES = {
    "s/n": "sn",
    "s.no.": "sn",
    "s.no": "sn",
    "sl": "sn",
    "date": "date",
    "received date": "date",
    "issue date": "date",
    "item name": "item",
    "name of item": "item",
    "name": "item",
    "description": "item",
    "sub category": "sub_category",
    "model": "model",
    "serial number": "serial",
    "serial no": "serial",
    "qty": "qty",
    "quantity": "qty",
    "rcvd quantity": "qty",
    "received by": "person",
    "receiver name": "person",
    "receiver's name": "person",
    "reporter name": "person",
    "cable operator": "person",
    "designation": "designation",
    "department": "department",
    "location": "location",
    "destination": "location",
    "equipment location": "location",
    "vendor name": "vendor",
    "vendor": "vendor",
    "invoice no": "reference",
    "challan no": "reference",
    "amount": "amount",
    "returned by": "returned_by",
    "returned date": "returned_date",
    "return date": "returned_date",
    "problem": "problem",
    "videographer name": "videographer",
    "remarks": "remarks",
    "pin": "pin",
    "lot. no.": "lot",
    "issue": "issued_text",
    "received qty": "received_qty",
    "stock qty": "stock_qty",
}


@dataclass
class Issue:
    ref: str
    problem: str
    value: str = ""


@dataclass
class ReadResult:
    snapshots: list = field(default_factory=list)  # dicts: kind, date, ref, data
    records: list = field(default_factory=list)  # dicts ready for LegacyRecord
    issues: list = field(default_factory=list)  # Issue
    units: list = field(default_factory=list)  # equipment detail rows with serials
    sources: dict = field(default_factory=dict)  # ref → row count


def clean_text(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, datetime):
        return v.date().isoformat()
    return re.sub(r"\s+", " ", str(v)).strip()


def parse_date(value, today=None):
    """Return (date or None, problem or ''). Never guesses a year."""
    today = today or date.today()
    if value in (None, ""):
        return None, ""
    if isinstance(value, time):
        return None, "zero date (Excel day 0, shown as 1899-12-30 or a bare time)"
    if isinstance(value, datetime):
        d = value.date()
    elif isinstance(value, date):
        d = value
    else:
        t = clean_text(value)
        d = None
        for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y-%m-%d", "%d/%m/%y", "%d-%m-%y", "%d.%m.%y"):
            try:
                d = datetime.strptime(t, fmt).date()
                break
            except ValueError:
                continue
        if d is None:
            return None, f"not a date: '{t}'"
    if d.year == 1899:
        return None, "zero date (1899-12-30)"
    if d < EARLIEST_PLAUSIBLE or d > today:
        return None, f"implausible date {d:%d-%m-%Y}"
    return d, ""


def parse_qty(value):
    """Return (int or None, original text, problem)."""
    if value in (None, ""):
        return None, "", ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if float(value).is_integer():
            return int(value), clean_text(value), ""
        return None, clean_text(value), f"fractional quantity {value}"
    t = clean_text(value)
    if re.fullmatch(r"\d+", t):
        return int(t), t, ""
    return None, t, f"quantity written as text '{t}'"


def parse_amount(value):
    if value in (None, ""):
        return None
    try:
        return Decimal(clean_text(value).replace(",", ""))
    except InvalidOperation:
        return None


def _num(v):
    if v in (None, ""):
        return 0
    if isinstance(v, (int, float)):
        return int(v)
    t = clean_text(v)
    return int(t) if t.isdigit() else t  # keep odd text so it shows in the exceptions report


# --- file / sheet date helpers --------------------------------------------------------------

MONTHS = {
    m: i
    for i, m in enumerate(
        [
            "january",
            "february",
            "march",
            "april",
            "may",
            "june",
            "july",
            "august",
            "september",
            "october",
            "november",
            "december",
        ],
        start=1,
    )
}


def month_of_file(path: Path):
    """'12 December-2026.xlsx' → (2026, 12)."""
    m = re.search(r"(\d{1,2})\s+([A-Za-z]+)[ -]+(\d{4})", path.stem)
    if not m:
        return None
    return int(m.group(3)), int(m.group(1))


def sheet_day(sheet_name, file_month):
    """Day of month from a sheet name like '01-12-2026 ', '09.12.2026' or '31-10-20026 (2)'."""
    m = re.match(r"\s*(\d{1,2})[-./](\d{1,2})[-./](\d{2,5})", sheet_name)
    if not m or not file_month:
        return None, f"sheet name '{sheet_name.strip()}' has no recognisable date"
    day, month = int(m.group(1)), int(m.group(2))
    year, fmonth = file_month
    problem = ""
    if month != fmonth:
        problem = f"sheet '{sheet_name.strip()}' is dated month {month} inside the month-{fmonth} file"
    if len(m.group(3)) not in (2, 4):
        problem = f"sheet name '{sheet_name.strip()}' has a mistyped year; the file's year {year} was used"
    try:
        return date(year, month, day), problem
    except ValueError:
        return None, f"sheet name '{sheet_name.strip()}' is not a real date"


# --- Daily Summary ------------------------------------------------------------------------------


def read_daily_summary_sheet(ws, ref):
    rows, category, issues = [], None, []
    header_seen = False
    for n, row in enumerate(ws.iter_rows(values_only=True, max_col=13), start=1):
        a = clean_text(row[0]) if row else ""
        b = clean_text(row[1]) if len(row) > 1 else ""
        if not header_seen:
            header_seen = a.upper() == "SL" and b.upper() == "DESCRIPTION"
            continue
        if len(a) == 1 and a.upper() in CATEGORY_LETTERS and b:
            category = {"code": a.upper(), "name": b}
            continue
        if not b or not a.isdigit():
            continue
        vals = {
            key: (_num(row[i + 2]) if key not in ("out_location", "remarks") else clean_text(row[i + 2]))
            for i, (key, _label) in enumerate(SUMMARY_COLUMNS)
            if i + 2 < len(row)
        }
        for key in ("total", "issue", "correspondent", "out_station", "missing", "mnt", "stock", "damage", "in_hand"):
            if isinstance(vals.get(key), str):
                issues.append(Issue(f"{ref} › row {n}", f"{key} is text, not a number", vals[key]))
        buckets = sum(
            vals.get(k, 0)
            for k in ("issue", "correspondent", "out_station", "missing", "mnt", "stock", "damage", "in_hand")
            if isinstance(vals.get(k), int)
        )
        if row[2] in (None, "") and buckets:
            issues.append(Issue(f"{ref} › row {n}", "Total Qty is empty but other columns have quantities", b))
        elif isinstance(vals.get("total"), int) and buckets != vals["total"]:
            issues.append(Issue(f"{ref} › row {n}", f"columns add up to {buckets}, Total Qty says {vals['total']}", b))
        rows.append(
            {
                "row": n,
                "category": category["code"] if category else "",
                "category_name": category["name"] if category else "",
                "sl": int(a),
                "description": b,
                **vals,
            }
        )
    if not header_seen:
        issues.append(Issue(ref, "no SL / DESCRIPTION header found; sheet skipped"))
    return rows, issues


# --- SD Memory Card daily sheet ----------------------------------------------------------------------


def read_memory_card_sheet(ws, ref):
    issued, summary, issues = [], {}, []
    mode = None
    for n, row in enumerate(ws.iter_rows(values_only=True, max_col=6), start=1):
        cells = [clean_text(c) for c in row] + [""] * 6
        if cells[0].upper() == "REPORTER NAME":
            mode = "issues"
            continue
        if cells[1].upper() == "TOTAL" and mode == "issues":
            mode = None
            continue
        if cells[1].upper() == "CARD SUMMARY":
            mode = "summary"
            continue
        if mode == "issues" and (cells[0] or cells[1]):
            d, problem = parse_date(row[3] if len(row) > 3 else None)
            if problem:
                issues.append(Issue(f"{ref} › row {n}", problem, cells[3]))
            qty, _t, qp = parse_qty(row[2] if len(row) > 2 else None)
            issued.append(
                {
                    "row": n,
                    "reporter": cells[0],
                    "card": cells[1],
                    "qty": qty,
                    "date": d.isoformat() if d else cells[3],
                    "storage": cells[4],
                    "remarks": cells[5],
                }
            )
        elif mode == "summary" and cells[1]:
            qty, _t, _p = parse_qty(row[2] if len(row) > 2 else None)
            summary[cells[1].upper()] = qty
    return {"issued": issued, "summary": summary}, issues


# --- registers -------------------------------------------------------------------------------------------


def _header_map(row):
    mapping = {}
    for i, v in enumerate(row):
        key = HEADER_ALIASES.get(re.sub(r"\s+", " ", clean_text(v).lower()))
        if key and key not in mapping:
            mapping[key] = i
    return mapping


def read_register_sheet(ws, ref, kind, today=None):
    """Generic reader for the issue / receive / maintenance / lost registers."""
    header, records, issues, group = None, [], [], ""
    for n, row in enumerate(ws.iter_rows(values_only=True, max_col=20), start=1):
        if header is None:
            m = _header_map(row)
            if "item" in m and ("qty" in m or "serial" in m or "model" in m):
                header = m
            continue
        get = {k: (row[i] if i < len(row) else None) for k, i in header.items()}
        values = {k: clean_text(v) for k, v in get.items()}
        meaningful = [values.get(k) for k in ("item", "model", "serial", "qty", "person", "date")]
        if not any(meaningful):
            continue
        # Section label rows (e.g. "Video Cable" in the broadcast sheet): text only in the first column.
        non_empty = [clean_text(c) for c in row if clean_text(c)]
        if len(non_empty) == 1 and clean_text(row[0]) and not values.get("item"):
            group = clean_text(row[0])
            continue
        rref = f"{ref} › row {n}"
        problems = []
        d, p = parse_date(get.get("date"), today)
        if p:
            problems.append(p)
        rd, p = parse_date(get.get("returned_date"), today)
        if p:
            problems.append("returned " + p)
        qty, qty_text, p = parse_qty(get.get("qty"))
        if p:
            problems.append(p)
        item = values.get("item") or group
        if not item:
            problems.append("no item name")
        if kind in ("ISSUE_FIXED", "ISSUE_TEMP", "CUSTODY") and not values.get("person"):
            problems.append("no recipient")
        if kind in ("ISSUE_FIXED", "ISSUE_TEMP", "RECEIPT") and not get.get("date"):
            problems.append("no date")
        remarks = " | ".join(
            x
            for x in (
                values.get("problem"),
                values.get("remarks"),
                values.get("pin") and f"PIN {values['pin']}",
                values.get("videographer") and f"Videographer: {values['videographer']}",
            )
            if x
        )
        rec = {
            "kind": kind,
            "record_date": d,
            "date_text": values.get("date", "")[:60],
            "item_text": item[:250],
            "model_text": values.get("model", "")[:150],
            "serial_text": values.get("serial", "")[:150],
            "qty": qty,
            "qty_text": qty_text[:60],
            "person_text": values.get("person", "")[:150],
            "designation_text": values.get("designation", "")[:120],
            "department_text": values.get("department", "")[:120],
            "location_text": values.get("location", "")[:150],
            "vendor_text": values.get("vendor", "")[:150],
            "reference_text": values.get("reference", "")[:100],
            "amount": parse_amount(get.get("amount")),
            "returned_by_text": values.get("returned_by", "")[:150],
            "returned_date": rd,
            "remarks": remarks,
            "group_text": (group or ws.title)[:150],
            "source_ref": rref[:250],
            "raw": {k: v for k, v in values.items() if v},
            "issues": problems,
        }
        records.append(rec)
        issues.extend(Issue(rref, p, item) for p in problems)
    if header is None:
        issues.append(Issue(ref, "no header row recognised; sheet skipped"))
    return records, issues


# --- equipment details (serials per model) ------------------------------------------------------------------


def read_equipment_sheet(ws, ref):
    header, units = None, []
    for n, row in enumerate(ws.iter_rows(values_only=True, max_col=12), start=1):
        if header is None:
            m = _header_map(row)
            if "serial" in m:
                header = m
            continue
        values = {k: clean_text(row[i]) if i < len(row) else "" for k, i in header.items()}
        if not (values.get("serial") or values.get("item") or values.get("model")):
            continue
        units.append({"source_ref": f"{ref} › row {n}", "sheet": ws.title, **values})
    return units


# --- the whole archive ---------------------------------------------------------------------------------------

REGISTER_FILES = {
    "Purchase Equipments/Equipment's Received Register.xlsx": lambda sheet: "RECEIPT",
    "Maintenance Report/Maintenance Report.xlsx": lambda sheet: "MAINTENANCE",
    "Lost & Damage Equipment List.xlsx": lambda sheet: "LOST_DAMAGE",
    "Daily Issue & Return Summary/Daily Issue & Return Summary.xlsx": lambda sheet: (
        "ISSUE_FIXED"
        if "fixed" in sheet.lower()
        else "ISSUE_TEMP"
        if "temporary" in sheet.lower()
        else "SATELLITE"
        if "satellite" in sheet.lower()
        else "CUSTODY"
    ),
}
EQUIPMENT_FILE = "Equipments Details/Daily Equipment Details.xlsx"
# Release 2 (office IT, fixed assets): archived, not read in Release 1.
SKIPPED_FILES = (
    "Equipments Details/Operation Equipment Details .xlsx",
    "Daily Issue & Return Summary/L-17 Fixed Asset.xlsx",
)


def read_archive(root: Path, today=None) -> ReadResult:
    root = Path(root)
    out = ReadResult()
    for path in sorted(root.rglob("*.xlsx")):
        rel = path.relative_to(root).as_posix()
        if path.name.startswith("~$") or rel in SKIPPED_FILES or rel.startswith("migration-"):
            continue
        wb = load_workbook(path, read_only=True, data_only=True)
        try:
            if rel.startswith("Summary-"):
                fm = month_of_file(path)
                for ws in wb.worksheets:
                    ref = f"{rel} › {ws.title.strip()}"
                    day, problem = sheet_day(ws.title, fm)
                    if problem:
                        out.issues.append(Issue(ref, problem))
                    rows, issues = read_daily_summary_sheet(ws, ref)
                    out.issues.extend(issues)
                    if rows:
                        out.snapshots.append({"kind": "DAILY_SUMMARY", "date": day, "ref": ref, "data": {"rows": rows}})
                        out.sources[ref] = len(rows)
            elif rel.startswith("SD Memory Card"):
                fm = month_of_file(path)
                for ws in wb.worksheets:
                    ref = f"{rel} › {ws.title.strip()}"
                    day, problem = sheet_day(ws.title, fm)
                    if problem:
                        out.issues.append(Issue(ref, problem))
                    data, issues = read_memory_card_sheet(ws, ref)
                    out.issues.extend(issues)
                    out.snapshots.append({"kind": "MEMORY_CARD", "date": day, "ref": ref, "data": data})
                    out.sources[ref] = len(data["issued"])
            elif rel in REGISTER_FILES:
                for ws in wb.worksheets:
                    ref = f"{rel} › {ws.title.strip()}"
                    records, issues = read_register_sheet(ws, ref, REGISTER_FILES[rel](ws.title), today)
                    out.records.extend(records)
                    out.issues.extend(issues)
                    out.sources[ref] = len(records)
            elif rel == EQUIPMENT_FILE:
                for ws in wb.worksheets:
                    if ws.title.strip().lower() in ("summary",) or ws.title.lower().startswith("sheet"):
                        continue
                    units = read_equipment_sheet(ws, f"{rel} › {ws.title.strip()}")
                    out.units.extend(units)
                    out.sources[f"{rel} › {ws.title.strip()}"] = len(units)
        finally:
            wb.close()
    _duplicate_serials(out)
    return out


def _duplicate_serials(out):
    """A serial listed twice (unit sheets or custody sheets) is reported for a decision, never merged."""
    seen = {}
    for u in out.units:
        s = re.sub(r"\s+", "", u.get("serial", "")).upper()
        if not s or s in ("N/A", "NA", "-"):
            continue
        seen.setdefault(s, []).append(u["source_ref"])
    for s, refs in seen.items():
        if len(refs) > 1:
            out.issues.append(Issue(refs[0], f"serial {s} appears {len(refs)} times: " + "; ".join(refs[1:4]), s))


def latest_summary(result: ReadResult):
    dated = [s for s in result.snapshots if s["kind"] == "DAILY_SUMMARY" and s["date"]]
    return max(dated, key=lambda s: (s["date"], s["ref"])) if dated else None
