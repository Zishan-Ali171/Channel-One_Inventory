"""The posting service: the ONLY code that changes stock.

post() runs in one database transaction:
  1. lock the document row; refuse if it is not ready (BR-14) or already posted (BR-15)
  2. re-validate the header and every line (BR-03 … BR-17)
  3. lock serialized units (id order), then stock positions (key order) – a
     fixed lock order means two people posting at once cannot deadlock
  4. refuse if any position would go below zero (BR-05) or a unit is no longer
     where the line says (BR-06)
  5. write two ledger entries per line (−from, +to), update positions and units
  6. assign the gap-free document number and audit the posting
Any error rolls everything back.
"""

from collections import defaultdict

from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.accounts.permissions import has_cap
from apps.audit.services import record
from apps.core.models import next_value
from apps.masterdata.models import AssetUnit, Store, normalise_serial

from .constants import DocStatus, DocType, status_label
from .models import DocumentLine, LedgerEntry, StockDocument
from .rules import RuleError, validate_header, validate_line


class PostingError(RuleError):
    pass


class AlreadyPosted(PostingError):
    def __init__(self, doc):
        super().__init__(f"This document was already posted as {doc.doc_no}.")
        self.document = doc


def capability_for(doc_type) -> str:
    if doc_type == DocType.OPN:
        return "manage_masterdata"
    if doc_type == DocType.REV:
        return "request_reversal"
    return "operate_inventory"


def requires_approval(doc_type) -> bool:
    from apps.approvals.models import ApprovalSwitch

    return ApprovalSwitch.required(doc_type)


def _key(item_id, store_id, status, holder_id, location_id):
    return (item_id, store_id, status, holder_id, location_id)


def _sort_key(k):
    return tuple(-1 if v is None else v for v in k[:2]) + (k[2],) + tuple(-1 if v is None else v for v in k[3:])


def _lock_positions(keys):
    """Create missing rows and lock every position the document touches, in key order."""
    current = {}
    with connection.cursor() as cur:
        for k in sorted(keys, key=_sort_key):
            item_id, store_id, status, holder_id, location_id = k
            cur.execute(
                "INSERT INTO inventory_stockposition"
                " (item_id, store_id, status, holder_id, location_id, qty, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, 0, now()) "
                "ON CONFLICT (item_id, store_id, status, holder_id, location_id) DO NOTHING",
                [item_id, store_id, status, holder_id, location_id],
            )
            cur.execute(
                "SELECT id, qty FROM inventory_stockposition WHERE item_id = %s AND store_id = %s AND status = %s "
                "AND holder_id IS NOT DISTINCT FROM %s AND location_id IS NOT DISTINCT FROM %s FOR UPDATE",
                [item_id, store_id, status, holder_id, location_id],
            )
            current[k] = cur.fetchone()
    return current


def _who(line, side):
    holder = getattr(line, f"{side}_holder")
    location = getattr(line, f"{side}_location")
    bits = [status_label(getattr(line, f"{side}_status"))]
    if holder:
        bits.append(f"with {holder.name}")
    if location:
        bits.append(f"at {location.name}")
    return " ".join(bits)


def post(document_id, user, *, via_approval=False) -> StockDocument:
    with transaction.atomic():
        doc = (
            StockDocument.objects.select_for_update(of=("self",))
            .select_related("holder", "destination")
            .get(pk=document_id)
        )
        if doc.status == DocStatus.POSTED:
            raise AlreadyPosted(doc)
        if doc.status in (DocStatus.REJECTED, DocStatus.CANCELLED):
            raise PostingError(f"This document is {doc.get_status_display().lower()} and cannot be posted.")
        if requires_approval(doc.doc_type):
            if doc.status != DocStatus.APPROVED:
                raise PostingError("This document type needs approval before it can be posted.")
        elif doc.status not in (DocStatus.DRAFT, DocStatus.APPROVED):
            raise PostingError("Only drafts can be posted.")
        if not via_approval and not has_cap(user, capability_for(doc.doc_type)):
            raise PostingError("You do not have permission to post this document type.")
        if doc.is_legacy:
            raise PostingError("Legacy (migrated) documents never change stock.")

        validate_header(doc, user if not via_approval else doc.created_by)
        lines = list(
            doc.lines.select_related(
                "item", "unit", "from_holder", "to_holder", "from_location", "to_location"
            ).order_by("line_no")
        )
        if not lines:
            raise PostingError("The document has no lines.")
        seen_units = set()
        for line in lines:
            validate_line(doc, line, line.item, line.unit)
            if line.unit_id:
                if line.unit_id in seen_units:
                    raise PostingError(f"Unit {line.unit.serial_no} appears twice in this document.")
                seen_units.add(line.unit_id)
        if doc.doc_type == DocType.REV:
            _check_reversal_lines(doc, lines)

        store_id = doc.store_id
        # 3a. lock serialized units in id order
        units = {
            u.pk: u for u in AssetUnit.objects.select_for_update().filter(pk__in=sorted(seen_units)).order_by("pk")
        }
        # 3b. compute the net change per position and lock those positions
        deltas = defaultdict(int)
        for line in lines:
            if line.from_status:
                deltas[_key(line.item_id, store_id, line.from_status, line.from_holder_id, line.from_location_id)] -= (
                    line.qty
                )
            if line.to_status:
                deltas[_key(line.item_id, store_id, line.to_status, line.to_holder_id, line.to_location_id)] += line.qty
        current = _lock_positions(deltas.keys())

        # 4. guards
        by_key_line = {}
        for line in lines:
            if line.from_status:
                by_key_line.setdefault(
                    _key(line.item_id, store_id, line.from_status, line.from_holder_id, line.from_location_id), line
                )
        for line in lines:
            if not line.unit_id:
                continue
            u = units[line.unit_id]
            if (u.status, u.holder_id, u.location_id) != (line.from_status, line.from_holder_id, line.from_location_id):
                where = status_label(u.status) if u.status else "not on the books"
                raise PostingError(
                    f"{line.item.name} S/N {u.serial_no} is now “{where}”"
                    f"{' with ' + u.holder.name if u.holder_id else ''}, not "
                    f"“{_who(line, 'from')}”. It may have been moved by another document."
                )
        for k, delta in deltas.items():
            _pos_id, qty = current[k]
            if qty + delta < 0:
                line = by_key_line[k]
                raise PostingError(f"Only {qty} {line.item.name} {_who(line, 'from')}; this document needs {-delta}.")

        # 5. write
        now = timezone.now()
        year = timezone.localtime(now).year
        doc_no = f"{doc.doc_type}-{year}-{next_value(f'DOC-{doc.doc_type}-{year}'):06d}"
        with connection.cursor() as cur:
            for k, delta in deltas.items():
                if delta:
                    cur.execute(
                        "UPDATE inventory_stockposition SET qty = qty + %s, updated_at = now() WHERE id = %s",
                        [delta, current[k][0]],
                    )
        entries = []
        for line in lines:
            unit = units.get(line.unit_id) if line.unit_id else None
            if line.from_status is None and line.item.is_serial and unit is None:
                unit = _create_unit(line, doc)
            if line.from_status:
                entries.append(
                    LedgerEntry(
                        document=doc,
                        line=line,
                        item_id=line.item_id,
                        unit=unit,
                        store_id=store_id,
                        status=line.from_status,
                        holder_id=line.from_holder_id,
                        location_id=line.from_location_id,
                        qty_delta=-line.qty,
                        posted_at=now,
                        posted_by=user,
                    )
                )
            if line.to_status:
                entries.append(
                    LedgerEntry(
                        document=doc,
                        line=line,
                        item_id=line.item_id,
                        unit=unit,
                        store_id=store_id,
                        status=line.to_status,
                        holder_id=line.to_holder_id,
                        location_id=line.to_location_id,
                        qty_delta=line.qty,
                        posted_at=now,
                        posted_by=user,
                    )
                )
            if unit is not None:
                AssetUnit.objects.filter(pk=unit.pk).update(
                    status=line.to_status,
                    holder_id=line.to_holder_id,
                    location_id=line.to_location_id,
                    status_since=now,
                    version=unit.version + 1,
                )
        LedgerEntry.objects.bulk_create(entries)

        doc.status = DocStatus.POSTED
        doc.doc_no = doc_no
        doc.posted_by = user
        doc.posted_at = now
        doc.save(update_fields=["status", "doc_no", "posted_by", "posted_at"])
        record(
            action="DOC_POST",
            module="inventory",
            user=user,
            object_type="stock_document",
            object_id=doc.pk,
            object_repr=doc_no,
            after={
                "doc_type": doc.doc_type,
                "lines": len(lines),
                "moves": [
                    f"{ln.item.item_code} x{ln.qty}: {_who(ln, 'from') if ln.from_status else 'new'}"
                    f" -> {_who(ln, 'to') if ln.to_status else 'removed'}"
                    for ln in lines
                ][:50],
            },
        )
        return doc


def _create_unit(line, doc):
    serial = normalise_serial(line.new_serial)
    if AssetUnit.objects.filter(item_id=line.item_id, serial_no=serial).exists():
        raise PostingError(f"{line.item.name}: serial {serial} already exists (BR-07).")
    tag = normalise_serial(line.new_asset_tag)
    if tag and AssetUnit.objects.filter(asset_tag=tag).exists():
        raise PostingError(f"Asset tag {tag} is already used.")
    warranty = None
    if line.item.default_warranty_months and doc.doc_type == DocType.GRN:
        warranty = add_months(doc.doc_date, line.item.default_warranty_months)
    try:
        with transaction.atomic():
            unit = AssetUnit.objects.create(
                item_id=line.item_id,
                serial_no=serial,
                unit_label=line.new_label,
                asset_tag=tag or None,
                receipt_line=line if doc.doc_type == DocType.GRN else None,
                warranty_until=warranty,
                status=None,
                version=0,
            )
    except IntegrityError as exc:
        raise PostingError(f"{line.item.name}: serial {serial} or its label/tag is already used.") from exc
    DocumentLine.objects.filter(pk=line.pk).update(unit=unit)
    line.unit = unit
    return unit


def _check_reversal_lines(doc, lines):
    original = doc.reverses
    if original is None or original.status != DocStatus.POSTED:
        raise PostingError("Only posted documents can be reversed.")
    if original.doc_type == DocType.REV:
        raise PostingError("A reversal cannot itself be reversed. Create a new document instead.")
    expected = sorted(
        (
            ln.item_id,
            ln.unit_id,
            ln.qty,
            ln.to_status,
            ln.from_status,
            ln.to_holder_id,
            ln.from_holder_id,
            ln.to_location_id,
            ln.from_location_id,
        )
        for ln in original.lines.all()
    )
    actual = sorted(
        (
            ln.item_id,
            ln.unit_id,
            ln.qty,
            ln.from_status,
            ln.to_status,
            ln.from_holder_id,
            ln.to_holder_id,
            ln.from_location_id,
            ln.to_location_id,
        )
        for ln in lines
    )
    if expected != actual:
        raise PostingError("The reversal lines must be the exact opposite of the original document.")


def add_months(d, months):
    import calendar

    month_index = d.month - 1 + months
    year, month = d.year + month_index // 12, month_index % 12 + 1
    return d.replace(year=year, month=month, day=min(d.day, calendar.monthrange(year, month)[1]))


def default_store():
    store = Store.default()
    if store is None:
        raise PostingError("No store is configured.")
    return store
