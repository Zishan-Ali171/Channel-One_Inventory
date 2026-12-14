"""Read-only queries for the screens. Current figures come from stock positions;
figures "as of" a past moment are summed from the ledger (design §6)."""

from collections import defaultdict

from django.db.models import Q, Sum
from django.utils import timezone

from apps.masterdata.models import AssetUnit, Category, Item

from .constants import ACTIVE, DocStatus, DocType, IssueKind, Status
from .models import DocumentLine, LedgerEntry, StockDocument, StockPosition

S = Status
SUMMARY_COLUMNS = [
    S.ISSUED,
    S.WITH_CORRESPONDENT,
    S.OUT_STATION,
    S.MISSING,
    S.IN_MAINTENANCE,
    S.STOCK,
    S.DAMAGED,
    S.IN_HAND,
]


def _rows_from(source_rows):
    """source_rows: iterable of (item_id, status, location_name, qty)."""
    data = defaultdict(lambda: defaultdict(int))
    locations = defaultdict(lambda: defaultdict(int))
    for item_id, status, location_name, q in source_rows:
        if not q:
            continue
        data[item_id][status] += q
        if status == S.OUT_STATION and location_name:
            locations[item_id][location_name] += q
    return data, locations


def daily_summary(at=None, category=None, include_inactive=False):
    """Rows grouped by category, one row per item, with the Daily Summary columns."""
    if at is None:
        src = StockPosition.objects.filter(qty__gt=0).values_list("item_id", "status", "location__name", "qty")
    else:
        src = (
            LedgerEntry.objects.filter(posted_at__lte=at)
            .values("item_id", "status", "location__name")
            .annotate(q=Sum("qty_delta"))
            .values_list("item_id", "status", "location__name", "q")
        )
    data, locations = _rows_from(src)
    items = Item.objects.select_related("category", "uom")
    if not include_inactive:
        items = items.filter(Q(is_active=True) | Q(pk__in=list(data.keys())))
    if category:
        items = items.filter(category=category)
    groups = []
    for cat in Category.objects.all():
        rows = []
        for item in items:
            if item.category_id != cat.pk:
                continue
            d = data.get(item.pk, {})
            total = sum(d.get(s, 0) for s in ACTIVE)
            rows.append(
                {
                    "item": item,
                    "total": total,
                    "cols": [d.get(s, 0) for s in SUMMARY_COLUMNS],
                    "out_locations": ", ".join(
                        f"{n} ({q})" if q > 1 else n for n, q in sorted(locations.get(item.pk, {}).items())
                    ),
                    "low": item.min_stock and (d.get(S.IN_HAND, 0) + d.get(S.STOCK, 0)) < item.min_stock,
                }
            )
        if rows:
            groups.append(
                {
                    "category": cat,
                    "rows": rows,
                    "totals": [sum(r["cols"][i] for r in rows) for i in range(len(SUMMARY_COLUMNS))],
                    "total": sum(r["total"] for r in rows),
                }
            )
    return groups


def item_history(item, limit=300):
    return (
        LedgerEntry.objects.filter(item=item)
        .select_related("document", "holder", "location", "unit", "posted_by")
        .order_by("-id")[:limit]
    )


def unit_history(unit):
    return (
        LedgerEntry.objects.filter(unit=unit)
        .select_related("document", "holder", "location", "posted_by")
        .order_by("-id")
    )


def person_history(person, limit=300):
    return (
        LedgerEntry.objects.filter(holder=person)
        .select_related("document", "item", "unit", "location")
        .order_by("-id")[:limit]
    )


def overdue_issues(now=None):
    """Temporary / Out Station issues past their expected return that are still (partly) out."""
    now = now or timezone.now()
    docs = (
        StockDocument.objects.filter(
            doc_type=DocType.ISS,
            status=DocStatus.POSTED,
            issue_kind__in=[IssueKind.TEMPORARY, IssueKind.OUT_STATION],
            expected_return_at__lt=now,
        )
        .select_related("holder", "destination")
        .order_by("expected_return_at")
    )
    result = []
    for doc in docs:
        if hasattr(doc, "reversed_by") and doc.reversed_by.status == DocStatus.POSTED:
            continue
        outstanding = []
        for ln in DocumentLine.objects.filter(document=doc).select_related("item", "unit"):
            if ln.unit_id:
                u = ln.unit
                if (u.status, u.holder_id, u.location_id) == (ln.to_status, ln.to_holder_id, ln.to_location_id):
                    outstanding.append((ln, 1))
            else:
                pos = StockPosition.objects.filter(
                    item_id=ln.item_id, status=ln.to_status, holder_id=ln.to_holder_id, location_id=ln.to_location_id
                ).first()
                still = min(ln.qty, pos.qty if pos else 0)
                if still:
                    outstanding.append((ln, still))
        if outstanding:
            result.append({"doc": doc, "lines": outstanding, "late_by": now - doc.expected_return_at})
    return result


def memory_cards(category_code):
    return (
        AssetUnit.objects.filter(item__category__code=category_code, status__isnull=False)
        .exclude(status=S.WRITTEN_OFF)
        .select_related("item", "holder", "location")
        .order_by("item__name", "unit_label", "serial_no")
    )


def dashboard_figures():
    pos = StockPosition.objects.filter(qty__gt=0)
    totals = dict(pos.values_list("status").annotate(q=Sum("qty")).values_list("status", "q"))
    low = 0
    for item in Item.objects.filter(is_active=True, min_stock__gt=0):
        have = sum(p for p in pos.filter(item=item, status__in=[S.IN_HAND, S.STOCK]).values_list("qty", flat=True))
        low += have < item.min_stock
    today = timezone.localdate()
    return {
        "item_types": Item.objects.filter(is_active=True).count(),
        "total_qty": sum(v for k, v in totals.items() if k in ACTIVE),
        "in_hand": totals.get(S.IN_HAND, 0),
        "low_stock": low,
        "overdue": len(overdue_issues()),
        "pending_approvals": StockDocument.objects.filter(status=DocStatus.SUBMITTED).count(),
        "today_docs": StockDocument.objects.filter(status=DocStatus.POSTED, posted_at__date=today).count(),
        "recent": StockDocument.objects.filter(status=DocStatus.POSTED)
        .select_related("holder")
        .order_by("-posted_at")[:10],
    }
