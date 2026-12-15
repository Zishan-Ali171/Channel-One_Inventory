"""Report definitions (SRS §6.6, RPT-01 … RPT-18).

Each report declares its filters and columns once. The same definition drives
the screen, the print layout and the Excel export, so the three always agree.
Columns marked `cost=True` are dropped for users without the `view_costs`
permission, in the page and in the export alike.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

from django.conf import settings
from django.db.models import Count, Q, Sum
from django.utils import timezone

from apps.inventory.constants import ACTIVE, HELD, DocStatus, DocType, IssueKind, Status, status_label
from apps.inventory.models import DocumentLine, LedgerEntry, StockPosition
from apps.inventory.queries import SUMMARY_COLUMNS, daily_summary, overdue_issues
from apps.masterdata.models import AssetUnit, Item

S = Status


@dataclass
class Col:
    label: str
    key: str
    cost: bool = False
    num: bool = False
    link: str = ""  # "doc", "item", "unit", "person"


@dataclass
class Report:
    code: str
    title: str
    description: str
    filters: list
    columns: list
    rows: object = None  # callable(params) -> list[dict]
    signoff: bool = False
    url: str = ""  # reports that live on their own screen
    group: str = "Stock"
    extra: dict = field(default_factory=dict)


# --- helpers ---------------------------------------------------------------------


def _day_range(params):
    tz = timezone.get_current_timezone()
    start = params.get("date_from")
    end = params.get("date_to")
    q = Q()
    if start:
        q &= Q(document__doc_date__gte=start)
    if end:
        q &= Q(document__doc_date__lte=end)
    return q, tz


def _text(q, value, *fields):
    if not value:
        return q
    sub = Q()
    for f in fields:
        sub |= Q(**{f"{f}__icontains": value})
    return q & sub


def _move(status, holder, location):
    parts = [status_label(status)] if status else ["outside the books"]
    if holder:
        parts.append(holder.name)
    if location:
        parts.append(location.name)
    return " · ".join(parts)


def _line_rows(doc_types, params, extra_q=None, order=("document__doc_date", "document__doc_no", "line_no")):
    q, _tz = _day_range(params)
    q &= Q(document__doc_type__in=doc_types, document__status=DocStatus.POSTED) & (extra_q or Q())
    q = _text(q, params.get("item"), "item__name", "item__item_code", "unit__serial_no", "new_serial")
    if params.get("category"):
        q &= Q(item__category=params["category"])
    lines = (
        DocumentLine.objects.filter(q)
        .select_related(
            "document",
            "document__holder",
            "document__department",
            "document__vendor",
            "document__destination",
            "document__created_by",
            "document__approved_by",
            "item",
            "item__category",
            "unit",
            "from_holder",
            "to_holder",
            "from_location",
            "to_location",
        )
        .order_by(*order)
    )
    for ln in lines:
        d = ln.document
        yield (
            ln,
            {
                "doc_no": d.doc_no,
                "doc_id": d.pk,
                "date": d.doc_date,
                "type": d.get_doc_type_display(),
                "item_code": ln.item.item_code,
                "item": ln.item.name,
                "item_id": ln.item_id,
                "model": ln.item.model,
                "serial": ln.unit.serial_no if ln.unit_id else ln.new_serial,
                "label": ln.unit.unit_label if ln.unit_id else ln.new_label,
                "unit_id": ln.unit_id,
                "qty": ln.qty,
                "from": _move(ln.from_status, ln.from_holder, ln.from_location),
                "to": _move(ln.to_status, ln.to_holder, ln.to_location),
                "holder": d.holder.name if d.holder_id else "",
                "person_id": d.holder_id,
                "department": d.department.name if d.department_id else "",
                "vendor": d.vendor.name if d.vendor_id else "",
                "reference": d.reference_no,
                "unit_cost": ln.unit_cost,
                "line_value": (ln.unit_cost * ln.qty) if ln.unit_cost is not None else None,
                "remarks": ln.remarks or d.remarks,
                "purpose": d.purpose,
                "created_by": d.created_by.username,
                "approved_by": d.approved_by.username if d.approved_by_id else "",
                "reason": d.reason_text,
            },
        )


# --- RPT-01 Daily Summary ---------------------------------------------------------


def rpt01(params):
    at = params.get("at")
    out = []
    for g in daily_summary(at=at, category=params.get("category")):
        out.append({"is_group": str(g["category"])})
        for n, r in enumerate(g["rows"], start=1):
            row = {
                "sl": n,
                "item": r["item"].name,
                "item_id": r["item"].pk,
                "total": r["total"],
                "out_locations": r["out_locations"],
                "remarks": r["item"].remarks,
                "is_low": r["low"],
            }
            for status, v in zip(SUMMARY_COLUMNS, r["cols"], strict=True):
                row[status] = v
            out.append(row)
        sub = {"sl": "", "item": "Subtotal", "total": g["total"], "is_subtotal": True}
        for status, v in zip(SUMMARY_COLUMNS, g["totals"], strict=True):
            sub[status] = v
        out.append(sub)
    return out


RPT01_COLS = [Col("SL", "sl"), Col("Description", "item", link="item"), Col("Total Qty", "total", num=True)]
# Same headings as the old Excel Daily Summary.
EXCEL_HEADINGS = {
    S.ISSUED: "Issue",
    S.WITH_CORRESPONDENT: "Correspondent",
    S.OUT_STATION: "Out Station",
    S.MISSING: "Missing",
    S.IN_MAINTENANCE: "MNT/Servicing",
    S.STOCK: "Stock",
    S.DAMAGED: "Damage",
    S.IN_HAND: "In Hand Qty",
}
for _s in SUMMARY_COLUMNS:
    RPT01_COLS.append(Col(EXCEL_HEADINGS.get(_s, status_label(_s)), _s, num=True))
    if _s == S.OUT_STATION:
        RPT01_COLS.append(Col("Out Station Location", "out_locations"))
RPT01_COLS.append(Col("Remarks", "remarks"))


# --- RPT-02 Current stock by status -------------------------------------------------


def rpt02(params):
    q = Q(qty__gt=0)
    if params.get("category"):
        q &= Q(item__category=params["category"])
    if params.get("status"):
        q &= Q(status=params["status"])
    q = _text(q, params.get("item"), "item__name", "item__item_code")
    pos = StockPosition.objects.filter(q).select_related("item", "item__category", "holder", "location")
    return [
        {
            "category": p.item.category.code,
            "item_code": p.item.item_code,
            "item": p.item.name,
            "item_id": p.item_id,
            "status": status_label(p.status),
            "holder": p.holder.name if p.holder_id else "",
            "person_id": p.holder_id,
            "location": p.location.name if p.location_id else "",
            "qty": p.qty,
        }
        for p in sorted(
            pos,
            key=lambda p: (
                p.item.category.sort_order,
                p.item.summary_row_order,
                p.item.name,
                ACTIVE.index(p.status) if p.status in ACTIVE else 99,
            ),
        )
    ]


# --- RPT-03/04/05/11/12/13 line reports ----------------------------------------------


def rpt03(params):
    extra = Q()
    if params.get("vendor"):
        extra &= Q(document__vendor__name__icontains=params["vendor"])
    return [r for _ln, r in _line_rows([DocType.GRN], params, extra)]


def rpt04(params):
    extra = Q()
    if params.get("issue_kind"):
        extra &= Q(document__issue_kind=params["issue_kind"])
    if params.get("holder"):
        extra &= Q(document__holder__name__icontains=params["holder"])
    if params.get("department"):
        extra &= Q(document__department=params["department"])
    rows = []
    for ln, r in _line_rows([DocType.ISS], params, extra):
        r["kind"] = ln.document.get_issue_kind_display().split(" (")[0]
        r["destination"] = ln.document.destination.name if ln.document.destination_id else ""
        r["expected"] = ln.document.expected_return_at
        rows.append(r)
    return rows


def rpt05(params):
    extra = Q()
    if params.get("holder"):
        extra &= Q(document__holder__name__icontains=params["holder"])
    return [r for _ln, r in _line_rows([DocType.RET], params, extra)]


MNT_IN_TYPES = [DocType.MNO, DocType.RET, DocType.MOV, DocType.OPN]


def _qty_maintenance_returns(item_ids):
    """For items counted by quantity there is no unit to follow, so match what came back
    (Maintenance in) to what was sent, first in first out per item: {sent line pk: back line}."""
    if not item_ids:
        return {}
    base = DocumentLine.objects.filter(item_id__in=item_ids, unit__isnull=True, document__status=DocStatus.POSTED)
    sent = base.filter(document__doc_type__in=MNT_IN_TYPES, to_status=S.IN_MAINTENANCE)
    came = base.filter(document__doc_type=DocType.MNI, from_status=S.IN_MAINTENANCE)
    events = sorted(
        [(ln.document.posted_at, 0, ln) for ln in sent.select_related("document")]
        + [(ln.document.posted_at, 1, ln) for ln in came.select_related("document")],
        key=lambda e: (e[0], e[1], e[2].pk),
    )
    waiting, matched = {}, {}
    for _, kind, ln in events:
        queue = waiting.setdefault(ln.item_id, [])
        if kind == 0:
            queue.append([ln, ln.qty])
            continue
        left = ln.qty
        while left and queue:
            take = min(left, queue[0][1])
            queue[0][1] -= take
            left -= take
            if queue[0][1] == 0:
                matched[queue.pop(0)[0].pk] = ln
    return matched


def rpt11(params):
    """Maintenance: each unit/qty sent out, with when (and how) it came back."""
    extra = Q()
    if params.get("technician"):
        extra &= Q(document__technician__icontains=params["technician"])
    # Anything that went into maintenance: a Maintenance-out document, but also a Return
    # where the item came back faulty, a Status change, or the opening balance (UAT finding).
    extra &= Q(to_status=S.IN_MAINTENANCE)
    found = list(_line_rows(MNT_IN_TYPES, params, extra))
    qty_back = _qty_maintenance_returns({ln.item_id for ln, _ in found if not ln.unit_id})
    rows = []
    for ln, r in found:
        if ln.unit_id:
            back = (
                DocumentLine.objects.filter(
                    unit_id=ln.unit_id,
                    document__doc_type=DocType.MNI,
                    document__status=DocStatus.POSTED,
                    document__posted_at__gt=ln.document.posted_at,
                )
                .select_related("document")
                .order_by("document__posted_at")
                .first()
            )
        else:
            back = qty_back.get(ln.pk)
        r.update(
            technician=ln.document.technician,
            problem=ln.remarks
            or ln.document.purpose
            or (f"Came back faulty from {ln.from_holder.name}" if ln.from_holder_id else ""),
            returned_on=back.document.doc_date if back else None,
            outcome=(f"{back.document.doc_no}: {status_label(back.to_status)}" if back else ""),
            now=status_label(ln.unit.status) if ln.unit_id else "",
        )
        state = params.get("mnt_state")
        if state == "open" and back:
            continue
        if state == "back" and not back:
            continue
        rows.append(r)
    return rows


def rpt12(params):
    rows = []
    for ln, r in _line_rows([DocType.INC, DocType.RCV, DocType.WOF], params):
        d = ln.document
        if params.get("incident_status") and ln.to_status != params["incident_status"]:
            continue
        r.update(
            outcome=status_label(ln.to_status),
            occurred=d.occurred_on,
            place=d.incident_place,
            reporter=d.reporter_name,
            videographer=d.videographer_name,
            what=d.purpose or d.reason_text,
        )
        rows.append(r)
    return rows


def rpt13(params):
    extra = Q()
    if params.get("user"):
        extra &= Q(document__created_by__username__icontains=params["user"])
    rows = []
    for ln, r in _line_rows([DocType.ADJ, DocType.REV], params, extra):
        r["reverses"] = ln.document.reverses.doc_no if ln.document.reverses_id else ""
        r["reason_code"] = ln.document.get_reason_code_display()
        rows.append(r)
    return rows


# --- RPT-06 Item movement (ledger) --------------------------------------------------------


def rpt06(params):
    q = Q()
    if params.get("date_from"):
        q &= Q(posted_at__gte=datetime.combine(params["date_from"], time.min, timezone.get_current_timezone()))
    if params.get("date_to"):
        q &= Q(posted_at__lte=datetime.combine(params["date_to"], time.max, timezone.get_current_timezone()))
    if params.get("category"):
        q &= Q(item__category=params["category"])
    q = _text(q, params.get("item"), "item__name", "item__item_code", "unit__serial_no")
    if not params.get("item") and not params.get("category"):
        return []  # the full ledger is too long to be useful: ask for an item or category
    entries = (
        LedgerEntry.objects.filter(q)
        .select_related("document", "item", "unit", "holder", "location", "posted_by")
        .order_by("item__name", "id")[:20000]
    )
    return [
        {
            "posted": e.posted_at,
            "doc_no": e.document.doc_no,
            "doc_id": e.document_id,
            "type": e.document.get_doc_type_display(),
            "item_code": e.item.item_code,
            "item": e.item.name,
            "item_id": e.item_id,
            "serial": e.unit.serial_no if e.unit_id else "",
            "unit_id": e.unit_id,
            "status": status_label(e.status),
            "holder": e.holder.name if e.holder_id else "",
            "location": e.location.name if e.location_id else "",
            "change": e.qty_delta,
            "by": e.posted_by.username,
        }
        for e in entries
    ]


# --- RPT-07 Low stock -----------------------------------------------------------------------


def rpt07(params):
    have = defaultdict(int)
    for item_id, status, q in StockPosition.objects.filter(qty__gt=0).values_list("item_id", "status", "qty"):
        have[(item_id, status)] += q
    items = (
        Item.objects.filter(is_active=True)
        .select_related("category")
        .order_by("category__sort_order", "summary_row_order", "name")
    )
    if params.get("category"):
        items = items.filter(category=params["category"])
    rows = []
    for it in items:
        in_store = have[(it.pk, S.IN_HAND)] + have[(it.pk, S.STOCK)]
        total = sum(have[(it.pk, s)] for s in ACTIVE)
        if in_store == 0 or (it.min_stock and in_store < it.min_stock):
            rows.append(
                {
                    "category": it.category.code,
                    "item_code": it.item_code,
                    "item": it.name,
                    "item_id": it.pk,
                    "min": it.min_stock,
                    "in_store": in_store,
                    "total": total,
                    "state": "Out of stock" if in_store == 0 else "Below minimum",
                    "short": max(it.min_stock - in_store, 0),
                }
            )
    return rows


# --- RPT-08 Holdings by holder --------------------------------------------------------------


def rpt08(params):
    q = Q(qty__gt=0, status__in=HELD) | Q(qty__gt=0, status=S.MISSING, holder__isnull=False)
    pos = StockPosition.objects.filter(q).select_related(
        "item", "holder", "holder__district", "holder__department", "location"
    )
    if params.get("holder_type"):
        pos = pos.filter(holder__type=params["holder_type"])
    if params.get("district"):
        pos = pos.filter(Q(holder__district=params["district"]) | Q(location=params["district"]))
    if params.get("holder"):
        pos = pos.filter(holder__name__icontains=params["holder"])
    rows = []
    for p in sorted(pos, key=lambda p: (p.holder.name, p.item.name)):
        serials = ", ".join(
            AssetUnit.objects.filter(item=p.item, status=p.status, holder=p.holder, location=p.location).values_list(
                "serial_no", flat=True
            )
        )
        rows.append(
            {
                "holder": p.holder.name,
                "person_id": p.holder_id,
                "holder_type": p.holder.get_type_display(),
                "district": p.holder.district.name if p.holder.district_id else "",
                "department": p.holder.department.name if p.holder.department_id else "",
                "item_code": p.item.item_code,
                "item": p.item.name,
                "item_id": p.item_id,
                "status": status_label(p.status),
                "location": p.location.name if p.location_id else "",
                "qty": p.qty,
                "serials": serials,
            }
        )
    return rows


# --- RPT-10 Overdue ---------------------------------------------------------------------------


def rpt10(params):
    rows = []
    for r in overdue_issues():
        d = r["doc"]
        if params.get("issue_kind") and d.issue_kind != params["issue_kind"]:
            continue
        if params.get("holder") and params["holder"].lower() not in d.holder.name.lower():
            continue
        late = r["late_by"]
        for ln, q in r["lines"]:
            rows.append(
                {
                    "doc_no": d.doc_no,
                    "doc_id": d.pk,
                    "holder": d.holder.name,
                    "person_id": d.holder_id,
                    "phone": d.holder.phone,
                    "kind": d.get_issue_kind_display().split(" (")[0],
                    "destination": d.destination.name if d.destination_id else "",
                    "expected": d.expected_return_at,
                    "late_days": late.days,
                    "late_hours": late.seconds // 3600,
                    "item": ln.item.name,
                    "item_id": ln.item_id,
                    "serial": ln.unit.serial_no if ln.unit_id else "",
                    "qty": q,
                }
            )
    return rows


# --- RPT-17 Department usage, RPT-18 Warranty ------------------------------------------------


def rpt17(params):
    q, _ = _day_range(params)
    q &= Q(document__doc_type=DocType.ISS, document__status=DocStatus.POSTED)
    data = (
        DocumentLine.objects.filter(q)
        .values("document__department__name", "item__item_code", "item__name")
        .annotate(qty=Sum("qty"), issues=Count("document", distinct=True))
        .order_by("document__department__name", "item__name")
    )
    return [
        {
            "department": r["document__department__name"] or "(not recorded)",
            "item_code": r["item__item_code"],
            "item": r["item__name"],
            "issues": r["issues"],
            "qty": r["qty"],
        }
        for r in data
    ]


def rpt18(params):
    months = params.get("months") or 3
    today = timezone.localdate()
    until = today + timedelta(days=int(months) * 31)
    units = (
        AssetUnit.objects.filter(warranty_until__isnull=False, warranty_until__lte=until, status__isnull=False)
        .exclude(status=S.WRITTEN_OFF)
        .select_related("item", "holder")
        .order_by("warranty_until")
    )
    return [
        {
            "item_code": u.item.item_code,
            "item": u.item.name,
            "item_id": u.item_id,
            "serial": u.serial_no,
            "unit_id": u.pk,
            "label": u.unit_label,
            "warranty_until": u.warranty_until,
            "state": "Expired" if u.warranty_until < today else f"{(u.warranty_until - today).days} days left",
            "status": status_label(u.status),
            "holder": u.holder.name if u.holder_id else "",
        }
        for u in units
    ]


# --- RPT-14 Daily memory card report ------------------------------------------------------------

CARD_SUMMARY = [
    ("NEWS ISSUE", (S.ISSUED,)),
    ("READY TO ISSUE", (S.IN_HAND,)),
    ("CORRESPONDENT", (S.WITH_CORRESPONDENT,)),
    ("OUT STATION", (S.OUT_STATION,)),
    ("STOCK", (S.STOCK,)),
    ("MAINTENANCE", (S.IN_MAINTENANCE,)),
    ("DAMAGE", (S.DAMAGED,)),
    ("LOST", (S.MISSING,)),
]


def memory_card_day(day):
    """Issues made on `day`, and the card summary at the end of that day (from the ledger)."""
    cat = settings.MEMORY_CARD_CATEGORY
    lines = (
        DocumentLine.objects.filter(
            document__doc_type=DocType.ISS,
            document__status=DocStatus.POSTED,
            document__doc_date=day,
            item__category__code=cat,
        )
        .select_related("document", "document__holder", "item", "unit")
        .order_by("document__holder__name", "unit__unit_label")
    )
    issues = [
        {
            "reporter": ln.document.holder.name if ln.document.holder_id else "",
            "card": (ln.unit.unit_label or ln.unit.serial_no) if ln.unit_id else "",
            "qty": ln.qty,
            "date": ln.document.doc_date,
            "storage": ln.item.name,
            "remarks": ln.remarks or ln.document.purpose,
            "doc_no": ln.document.doc_no,
            "doc_id": ln.document_id,
        }
        for ln in lines
    ]
    end = datetime.combine(day, time.max, timezone.get_current_timezone())
    totals = dict(
        LedgerEntry.objects.filter(item__category__code=cat, posted_at__lte=end)
        .values_list("status")
        .annotate(q=Sum("qty_delta"))
        .values_list("status", "q")
    )
    summary = [(label, sum(totals.get(s, 0) for s in statuses)) for label, statuses in CARD_SUMMARY]
    gross = sum(totals.get(s, 0) for s in ACTIVE)
    return issues, summary, gross


# --- the registry ------------------------------------------------------------------------------

DOC = Col("Document", "doc_no", link="doc")
DATE = Col("Date", "date")
ITEM = Col("Item", "item", link="item")
SERIAL = Col("Serial", "serial", link="unit")
QTY = Col("Qty", "qty", num=True)

REPORTS = [
    Report(
        "RPT-01",
        "Daily Technical Store Summary",
        "The Excel Daily Summary layout, for now or any past date and time.",
        ["at", "category"],
        RPT01_COLS,
        rpt01,
        group="Stock",
        url="inventory:summary",
    ),
    Report(
        "RPT-02",
        "Current stock by status",
        "Every item, split by status, holder and location.",
        ["category", "status", "item"],
        [
            Col("Cat.", "category"),
            Col("Code", "item_code"),
            ITEM,
            Col("Status", "status"),
            Col("Holder", "holder", link="person"),
            Col("Location", "location"),
            QTY,
        ],
        rpt02,
    ),
    Report(
        "RPT-03",
        "Stock received (Receive Register)",
        "Receipts with vendor, challan/invoice and (if permitted) cost.",
        ["date_from", "date_to", "vendor", "category", "item"],
        [
            DOC,
            DATE,
            Col("Vendor", "vendor"),
            Col("Challan / invoice", "reference"),
            Col("Code", "item_code"),
            ITEM,
            SERIAL,
            QTY,
            Col("Unit cost", "unit_cost", cost=True, num=True),
            Col("Value", "line_value", cost=True, num=True),
            Col("Remarks", "remarks"),
        ],
        rpt03,
        group="Movements",
    ),
    Report(
        "RPT-04",
        "Stock issued",
        "Issues by kind, holder and department.",
        ["date_from", "date_to", "issue_kind", "holder", "department", "category", "item"],
        [
            DOC,
            DATE,
            Col("Kind", "kind"),
            Col("Holder", "holder", link="person"),
            Col("Department", "department"),
            Col("Destination", "destination"),
            Col("Expected back", "expected"),
            Col("Code", "item_code"),
            ITEM,
            SERIAL,
            QTY,
            Col("Remarks", "remarks"),
        ],
        rpt04,
        group="Movements",
    ),
    Report(
        "RPT-05",
        "Returns",
        "What came back, from whom, and to which status.",
        ["date_from", "date_to", "holder", "category", "item"],
        [
            DOC,
            DATE,
            Col("Returned by", "holder", link="person"),
            Col("Code", "item_code"),
            ITEM,
            SERIAL,
            QTY,
            Col("From", "from"),
            Col("Back to", "to"),
            Col("Remarks", "remarks"),
        ],
        rpt05,
        group="Movements",
    ),
    Report(
        "RPT-06",
        "Item movement (ledger)",
        "Every ledger movement for an item, serial or category.",
        ["item", "category", "date_from", "date_to"],
        [
            Col("Posted", "posted"),
            DOC,
            Col("Type", "type"),
            Col("Code", "item_code"),
            ITEM,
            SERIAL,
            Col("Status", "status"),
            Col("Holder", "holder"),
            Col("Location", "location"),
            Col("Change", "change", num=True),
            Col("By", "by"),
        ],
        rpt06,
        group="Movements",
        extra={"needs": "Enter an item, serial or choose a category."},
    ),
    Report(
        "RPT-07",
        "Low stock / out of stock",
        "Items with nothing in the store, or below their minimum.",
        ["category"],
        [
            Col("Cat.", "category"),
            Col("Code", "item_code"),
            ITEM,
            Col("State", "state"),
            Col("In store", "in_store", num=True),
            Col("Minimum", "min", num=True),
            Col("Short by", "short", num=True),
            Col("Total Qty", "total", num=True),
        ],
        rpt07,
    ),
    Report(
        "RPT-08",
        "Holdings by holder",
        "Correspondent kits, staff holdings and out-station teams.",
        ["holder_type", "district", "holder"],
        [
            Col("Holder", "holder", link="person"),
            Col("Type", "holder_type"),
            Col("District", "district"),
            Col("Department", "department"),
            Col("Code", "item_code"),
            ITEM,
            Col("Status", "status"),
            Col("Location", "location"),
            QTY,
            Col("Serials", "serials"),
        ],
        rpt08,
        group="People",
    ),
    Report(
        "RPT-09",
        "Exit Clearance",
        "Everything one person holds, printable for signature.",
        [],
        [],
        None,
        group="People",
        url="masterdata:list",
    ),
    Report(
        "RPT-10",
        "Overdue returns",
        "Temporary and Out Station issues past their expected return.",
        ["issue_kind", "holder"],
        [
            DOC,
            Col("Holder", "holder", link="person"),
            Col("Phone", "phone"),
            Col("Kind", "kind"),
            Col("Destination", "destination"),
            Col("Expected back", "expected"),
            Col("Days late", "late_days", num=True),
            ITEM,
            SERIAL,
            QTY,
        ],
        rpt10,
        group="People",
    ),
    Report(
        "RPT-11",
        "Maintenance report",
        "Replaces Maintenance Report.xlsx: what went for repair and when it came back.",
        ["date_from", "date_to", "mnt_state", "technician", "item"],
        [
            DOC,
            Col("Sent", "date"),
            Col("Code", "item_code"),
            ITEM,
            SERIAL,
            QTY,
            Col("Technician", "technician"),
            Col("Problem", "problem"),
            Col("Returned", "returned_on"),
            Col("Outcome", "outcome"),
            Col("Status now", "now"),
        ],
        rpt11,
        group="Incidents",
    ),
    Report(
        "RPT-12",
        "Missing & damaged / write-offs",
        "Incidents, recoveries and write-offs, with a sign-off block.",
        ["date_from", "date_to", "incident_status", "item"],
        [
            DOC,
            DATE,
            Col("Type", "type"),
            Col("Code", "item_code"),
            ITEM,
            SERIAL,
            QTY,
            Col("Result", "outcome"),
            Col("Occurred", "occurred"),
            Col("Place", "place"),
            Col("Reporter", "reporter"),
            Col("Videographer", "videographer"),
            Col("Details", "what"),
        ],
        rpt12,
        signoff=True,
        group="Incidents",
    ),
    Report(
        "RPT-13",
        "Adjustments and reversals",
        "Every correction, who made it and who approved it.",
        ["date_from", "date_to", "user", "item"],
        [
            DOC,
            DATE,
            Col("Type", "type"),
            Col("Reverses", "reverses"),
            Col("Reason", "reason_code"),
            Col("Explanation", "reason"),
            Col("Code", "item_code"),
            ITEM,
            SERIAL,
            QTY,
            Col("From", "from"),
            Col("To", "to"),
            Col("Created by", "created_by"),
            Col("Approved by", "approved_by"),
        ],
        rpt13,
        group="Incidents",
    ),
    Report(
        "RPT-14",
        "Daily Memory Card report",
        "The Excel SD Memory Card daily sheet, for any date.",
        ["date"],
        [],
        None,
        group="Stock",
        url="reports:memory_cards",
    ),
    Report(
        "RPT-15",
        "User activity",
        "Actions per user, including after hours.",
        [],
        [],
        None,
        group="Audit",
        url="audit:activity",
    ),
    Report("RPT-16", "Audit log", "Search and export the audit log.", [], [], None, group="Audit", url="audit:list"),
    Report(
        "RPT-17",
        "Department-wise usage",
        "Issued quantities per department.",
        ["date_from", "date_to"],
        [
            Col("Department", "department"),
            Col("Code", "item_code"),
            Col("Item", "item"),
            Col("Issues", "issues", num=True),
            QTY,
        ],
        rpt17,
        group="People",
    ),
    Report(
        "RPT-18",
        "Warranty expiring",
        "Units whose warranty ends within the next months (or has ended).",
        ["months"],
        [
            Col("Code", "item_code"),
            ITEM,
            SERIAL,
            Col("Label", "label"),
            Col("Warranty until", "warranty_until"),
            Col("State", "state"),
            Col("Status", "status"),
            Col("Holder", "holder"),
        ],
        rpt18,
    ),
]

BY_CODE = {r.code: r for r in REPORTS}
ISSUE_KINDS = IssueKind.choices
