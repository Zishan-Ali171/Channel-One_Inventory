"""Physical stock count (FR-INV-11).

Quantity items: one line per item and in-store status; differences become an
Adjustment draft (which needs AGM approval by default).
Serialized items: one line per unit expected in the store; units not found
become a Missing incident draft. Units found that are not on the books must be
received or adjusted separately.
"""

from django.db import transaction
from django.utils import timezone

from apps.audit.services import record
from apps.masterdata.models import AssetUnit, Item

from . import documents
from .constants import IN_STORE, AdjustmentReason, DocType, Status
from .models import StockCount, StockCountLine, StockPosition
from .posting import default_store
from .rules import RuleError


@transaction.atomic
def open_count(category, user):
    count = StockCount.objects.create(category=category, store=default_store(), created_by=user)
    lines = []
    for item in Item.objects.filter(category=category, is_active=True):
        if item.is_serial:
            for u in AssetUnit.objects.filter(item=item, status__in=IN_STORE).order_by("serial_no"):
                lines.append(StockCountLine(count=count, item=item, unit=u, status=u.status, expected=1))
        else:
            have = dict(StockPosition.objects.filter(item=item, status__in=IN_STORE).values_list("status", "qty"))
            for status in IN_STORE:
                lines.append(StockCountLine(count=count, item=item, status=status, expected=have.get(status, 0)))
    StockCountLine.objects.bulk_create(lines)
    record(
        action="COUNT_OPEN",
        module="inventory",
        user=user,
        object_type="stock_count",
        object_id=count.pk,
        object_repr=f"Count #{count.pk} {category}",
    )
    return count


@transaction.atomic
def close_count(count, user):
    count = StockCount.objects.select_for_update().get(pk=count.pk)
    if count.state != StockCount.State.OPEN:
        raise RuleError("This count is already closed.")
    lines = list(count.lines.select_related("item", "unit"))
    if any(ln.counted is None for ln in lines):
        raise RuleError("Enter a counted figure on every line first (0 if none were found).")
    adj = inc = None
    for ln in lines:
        diff = ln.counted - ln.expected
        if not diff:
            continue
        if ln.unit_id:
            if ln.counted == 0:
                if inc is None:
                    inc = documents.create_draft(
                        DocType.INC,
                        user,
                        incident_kind=Status.MISSING,
                        occurred_on=timezone.localdate(),
                        purpose=f"Not found during stock count #{count.pk}",
                    )
                documents.add_line(inc, user, item=ln.item, unit=ln.unit, to_status=Status.MISSING)
            continue
        if adj is None:
            adj = documents.create_draft(
                DocType.ADJ,
                user,
                reason_code=AdjustmentReason.COUNT,
                reason_text=f"Differences found in stock count #{count.pk}",
            )
        if diff > 0:
            documents.add_line(adj, user, item=ln.item, source="", to_status=ln.status, qty=diff)
        else:
            documents.add_line(adj, user, item=ln.item, source=f"{ln.status}||", to_status="", qty=-diff)
    count.state = StockCount.State.CLOSED
    count.closed_by = user
    count.closed_at = timezone.now()
    count.adjustment = adj
    count.incident = inc
    count.save()
    record(
        action="COUNT_CLOSE",
        module="inventory",
        user=user,
        object_type="stock_count",
        object_id=count.pk,
        after={"adjustment": adj.pk if adj else None, "incident": inc.pk if inc else None},
    )
    return count
