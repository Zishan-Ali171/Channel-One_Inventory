"""Draft documents: create, edit header, add/remove lines, cancel, reverse.

Nothing here changes stock. Lines are validated with the same rules the
posting service uses, so problems show up while the user is still typing.
"""

from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from apps.audit.services import record
from apps.masterdata.models import AssetUnit, Item, normalise_serial

from .constants import HELD, ISSUE_TARGET, RULES, DocStatus, DocType, IssueKind, Status, status_label
from .models import DocumentLine, StockDocument, StockPosition
from .posting import default_store, requires_approval
from .rules import RuleError, expected_target_holder, expected_target_location, validate_header, validate_line

HEADER_AUDIT_FIELDS = (
    "doc_date",
    "issue_kind",
    "holder_id",
    "department_id",
    "destination_id",
    "expected_return_at",
    "vendor_id",
    "reference_no",
    "amount",
    "purpose",
    "remarks",
    "reason_code",
    "reason_text",
    "technician",
    "incident_kind",
    "occurred_on",
    "incident_place",
    "reporter_name",
    "videographer_name",
)


def _snapshot(doc):
    return {f: getattr(doc, f) for f in HEADER_AUDIT_FIELDS}


def _require_draft(doc):
    if doc.status != DocStatus.DRAFT:
        raise RuleError("Only drafts can be changed. Posted documents are corrected with a Reversal (BR-04).")


def create_draft(doc_type, user, *, idempotency_key=None, **header):
    """Creating twice with the same key returns the first draft (BR-15)."""
    if idempotency_key:
        existing = StockDocument.objects.filter(idempotency_key=idempotency_key).first()
        if existing:
            return existing
    doc = StockDocument(
        doc_type=doc_type,
        store=default_store(),
        created_by=user,
        doc_date=header.pop("doc_date", None) or timezone.localdate(),
        **header,
    )
    if idempotency_key:
        doc.idempotency_key = idempotency_key
    try:
        with transaction.atomic():
            doc.save()
            record(
                action="DOC_CREATE",
                module="inventory",
                user=user,
                object_type="stock_document",
                object_id=doc.pk,
                object_repr=doc.display_no,
                after={"doc_type": doc_type, **_snapshot(doc)},
            )
    except IntegrityError:
        existing = StockDocument.objects.filter(idempotency_key=idempotency_key).first()
        if existing:
            return existing
        raise
    return doc


@transaction.atomic
def update_header(doc, user, **changes):
    doc = StockDocument.objects.select_for_update().get(pk=doc.pk)
    _require_draft(doc)
    before = _snapshot(doc)
    holder_changed = "holder" in changes and changes["holder"] != doc.holder
    for k, v in changes.items():
        setattr(doc, k, v)
    if holder_changed and doc.lines.exists() and doc.doc_type in (DocType.ISS, DocType.RET, DocType.OPN):
        raise RuleError("Remove the lines before changing the holder.")
    doc.save()
    from apps.audit.services import model_diff

    b, a = model_diff(before, _snapshot(doc))
    if a:
        record(
            action="DOC_UPDATE",
            module="inventory",
            user=user,
            object_type="stock_document",
            object_id=doc.pk,
            object_repr=doc.display_no,
            before=b,
            after=a,
        )
    return doc


# --- line options (what can this item/unit do in this document?) ------------


def _source_value(status, holder_id, location_id):
    return f"{status}|{holder_id or ''}|{location_id or ''}"


def parse_source(value):
    if not value:
        return None, None, None
    status, holder, location = (value.split("|") + ["", ""])[:3]
    return status or None, int(holder) if holder else None, int(location) if location else None


def target_choices(doc):
    from_ok, to_ok = RULES[doc.doc_type]
    if doc.doc_type == DocType.ISS:
        return [ISSUE_TARGET[IssueKind(doc.issue_kind)]] if doc.issue_kind else []
    if doc.doc_type == DocType.INC:
        return [doc.incident_kind] if doc.incident_kind else []
    if doc.doc_type == DocType.OPN and not doc.holder_id:
        return [s for s in to_ok if s not in HELD]
    if doc.doc_type == DocType.OPN and doc.holder_id and not doc.destination_id:
        return [s for s in to_ok if s != Status.OUT_STATION]
    return list(to_ok)


def line_options(doc, item, unit=None):
    """Sources (where it can come from) and targets for one item or unit."""
    from_ok, _ = RULES[doc.doc_type]
    sources = []
    if unit is not None:
        if unit.status in from_ok and (doc.doc_type != DocType.RET or unit.holder_id == doc.holder_id):
            label = (
                status_label(unit.status)
                + (f" – {unit.holder.name}" if unit.holder_id else "")
                + (f" ({unit.location.name})" if unit.location_id else "")
            )
            sources.append(
                {"value": _source_value(unit.status, unit.holder_id, unit.location_id), "label": label, "available": 1}
            )
    elif not item.is_serial:
        qs = StockPosition.objects.filter(item=item, qty__gt=0, status__in=[s for s in from_ok if s]).select_related(
            "holder", "location"
        )
        if doc.doc_type == DocType.RET:
            qs = qs.filter(holder=doc.holder)
        order = {s: i for i, s in enumerate(from_ok)}
        for p in sorted(qs, key=lambda p: (order.get(p.status, 99), p.holder.name if p.holder else "")):
            label = (
                status_label(p.status)
                + (f" – {p.holder.name}" if p.holder_id else "")
                + (f" ({p.location.name})" if p.location_id else "")
            )
            sources.append(
                {
                    "value": _source_value(p.status, p.holder_id, p.location_id),
                    "label": f"{label} — {p.qty} available",
                    "available": p.qty,
                }
            )
    units = []
    if unit is None and item.is_serial:
        # A serialized item is moved unit by unit: offer the units that can take part.
        qs = AssetUnit.objects.filter(item=item, status__in=[s for s in from_ok if s]).select_related("holder")
        if doc.doc_type == DocType.RET:
            qs = qs.filter(holder=doc.holder)
        for u in qs.order_by("unit_label", "serial_no")[:50]:
            units.append(
                {
                    "ref": f"unit:{u.pk}",
                    "label": f"{u.unit_label + ' · ' if u.unit_label else ''}S/N {u.serial_no}",
                    "hint": status_label(u.status) + (f" – {u.holder.name}" if u.holder_id else ""),
                }
            )
    adds_new = None in from_ok and (unit is None)
    if adds_new:
        sources.insert(0, {"value": "", "label": "New stock (enters the books)", "available": None})
    targets = [
        {"value": s or "", "label": status_label(s) if s else "Remove from the books"} for s in target_choices(doc)
    ]
    return {
        "tracking": item.tracking,
        "sources": sources,
        "targets": targets,
        "needs_serial": item.is_serial and adds_new,
        "units": units,
    }


@transaction.atomic
def add_line(
    doc,
    user,
    *,
    item,
    unit=None,
    source="",
    to_status="",
    qty=1,
    new_serial="",
    new_label="",
    new_asset_tag="",
    unit_cost=None,
    remarks="",
):
    doc = StockDocument.objects.select_for_update(of=("self",)).select_related("holder", "destination").get(pk=doc.pk)
    _require_draft(doc)
    from_status, from_holder_id, from_location_id = parse_source(source)
    if unit is not None and from_status is None and doc.doc_type != DocType.REV:
        from_status, from_holder_id, from_location_id = unit.status, unit.holder_id, unit.location_id
    to_status = to_status or None
    from_holder = None
    if from_holder_id:
        from apps.masterdata.models import Person

        from_holder = Person.objects.get(pk=from_holder_id)
    line = DocumentLine(
        document=doc,
        item=item,
        unit=unit,
        qty=1 if item.is_serial else int(qty or 0),
        from_status=from_status,
        to_status=to_status,
        from_holder_id=from_holder_id,
        from_location_id=from_location_id,
        new_serial=normalise_serial(new_serial),
        new_label=(new_label or "").strip(),
        new_asset_tag=normalise_serial(new_asset_tag),
        unit_cost=unit_cost,
        remarks=(remarks or "").strip()[:250],
    )
    if to_status:
        th = expected_target_holder(doc, to_status, from_holder)
        tl = expected_target_location(doc, to_status)
        line.to_holder_id = th.pk if th else None
        line.to_location_id = tl.pk if tl else None
    if to_status and to_status not in target_choices(doc) and doc.doc_type != DocType.REV:
        raise RuleError(f"“{status_label(to_status)}” is not a valid destination for this document.")
    validate_line(doc, line, item, unit)
    _check_draft_duplicates(doc, line, item, unit)
    _check_available(doc, line, item)
    line.line_no = (doc.lines.aggregate(m=Max("line_no"))["m"] or 0) + 1
    line.save()
    return line


def _check_draft_duplicates(doc, line, item, unit):
    if unit is not None and doc.lines.filter(unit=unit).exists():
        raise RuleError(f"S/N {unit.serial_no} is already on this document.")
    if line.new_serial:
        if doc.lines.filter(item=item, new_serial=line.new_serial).exists():
            raise RuleError(f"Serial {line.new_serial} is already on this document.")
        if AssetUnit.objects.filter(item=item, serial_no=line.new_serial).exists():
            raise RuleError(f"{item.name}: serial {line.new_serial} already exists (BR-07).")
    if line.new_asset_tag and AssetUnit.objects.filter(asset_tag=line.new_asset_tag).exists():
        raise RuleError(f"Asset tag {line.new_asset_tag} is already used.")


def _check_available(doc, line, item):
    """Early warning only; the posting service re-checks under lock."""
    if not line.from_status or item.is_serial:
        return
    pos = StockPosition.objects.filter(
        item=item, status=line.from_status, holder_id=line.from_holder_id, location_id=line.from_location_id
    ).first()
    on_doc = sum(
        ln.qty
        for ln in doc.lines.filter(
            item=item,
            from_status=line.from_status,
            from_holder_id=line.from_holder_id,
            from_location_id=line.from_location_id,
        )
    )
    available = (pos.qty if pos else 0) - on_doc
    if line.qty > available:
        raise RuleError(
            f"Only {max(available, 0)} {item.name} in “{status_label(line.from_status)}”"
            f"{' with that holder' if line.from_holder_id else ''}; you entered {line.qty}."
        )


@transaction.atomic
def remove_line(doc, user, line_id):
    doc = StockDocument.objects.select_for_update().get(pk=doc.pk)
    _require_draft(doc)
    # Draft lines are working data, not history; removing one is allowed (the
    # document itself is never deleted and every posted line is permanent).
    doc.lines.filter(pk=line_id).delete()


@transaction.atomic
def cancel_draft(doc, user, reason=""):
    doc = StockDocument.objects.select_for_update().get(pk=doc.pk)
    if doc.status not in (DocStatus.DRAFT, DocStatus.REJECTED):
        raise RuleError("Only drafts can be cancelled.")
    doc.status = DocStatus.CANCELLED
    doc.cancelled_by = user
    doc.cancelled_at = timezone.now()
    doc.save(update_fields=["status", "cancelled_by", "cancelled_at"])
    record(
        action="DOC_CANCEL",
        module="inventory",
        user=user,
        object_type="stock_document",
        object_id=doc.pk,
        object_repr=doc.display_no,
        reason=reason,
    )
    return doc


def precheck(doc, user):
    """Run the header and line rules without posting (for the review screen)."""
    validate_header(doc, user)
    lines = list(doc.lines.select_related("item", "unit"))
    if not lines:
        raise RuleError("Add at least one line.")
    for ln in lines:
        validate_line(doc, ln, ln.item, ln.unit)
    return lines


# --- paste from Excel (FR-INV-04) ---------------------------------------------


def resolve_ref(text):
    """Find an item or unit from a code, serial, asset tag or exact name."""
    t = (text or "").strip()
    if not t:
        return None, None
    norm = normalise_serial(t)
    unit = (
        AssetUnit.objects.select_related("item", "holder", "location").filter(asset_tag=norm).first()
        or AssetUnit.objects.select_related("item", "holder", "location").filter(serial_no=norm).first()
    )
    if unit:
        return unit.item, unit
    item = (
        Item.objects.filter(item_code__iexact=t).first() or Item.objects.filter(name__iexact=t, is_active=True).first()
    )
    return item, None


def add_pasted(doc, user, text):
    """Each row: code-or-serial <TAB> qty [<TAB> serial for new units]. Returns (added, errors)."""
    added, errors = 0, []
    for n, raw in enumerate((text or "").splitlines(), start=1):
        if not raw.strip():
            continue
        cells = [c.strip() for c in raw.split("\t")]
        item, unit = resolve_ref(cells[0])
        if item is None:
            errors.append(f"Row {n}: “{cells[0]}” not found.")
            continue
        try:
            qty = int(cells[1]) if len(cells) > 1 and cells[1] else 1
        except ValueError:
            errors.append(f"Row {n}: quantity “{cells[1]}” is not a whole number.")
            continue
        opts = line_options(doc, item, unit)
        needed = qty
        sources = [s for s in opts["sources"] if s["available"] is None or s["available"] >= needed]
        targets = opts["targets"]
        if not sources or not targets:
            errors.append(f"Row {n}: {item.name} has nothing available for this document.")
            continue
        try:
            add_line(
                doc,
                user,
                item=item,
                unit=unit,
                source=sources[0]["value"],
                to_status=targets[0]["value"],
                qty=qty,
                new_serial=cells[2] if len(cells) > 2 else "",
            )
            added += 1
        except RuleError as exc:
            errors.append(f"Row {n}: {exc}")
    return added, errors


# --- returns: tick what came back (FR-INV / RET) --------------------------------


def holder_holdings(holder):
    """Everything a person holds now: qty positions and serialized units."""
    positions = list(
        StockPosition.objects.filter(holder=holder, qty__gt=0, status__in=HELD + (Status.MISSING,))
        .select_related("item", "location")
        .order_by("item__name")
    )
    rows = []
    for p in positions:
        if p.item.is_serial:
            for u in AssetUnit.objects.filter(
                item=p.item, holder=holder, status=p.status, location=p.location
            ).select_related("item", "location"):
                rows.append(
                    {
                        "kind": "unit",
                        "id": u.pk,
                        "item": p.item,
                        "unit": u,
                        "status": p.status,
                        "location": p.location,
                        "qty": 1,
                        "since": u.status_since,
                    }
                )
        else:
            rows.append(
                {
                    "kind": "pos",
                    "id": p.pk,
                    "item": p.item,
                    "unit": None,
                    "status": p.status,
                    "location": p.location,
                    "qty": p.qty,
                    "since": None,
                }
            )
    return rows


@transaction.atomic
def add_returns(doc, user, picks):
    """picks: list of (kind, id, qty, to_status)."""
    added = 0
    for kind, pk, qty, to_status in picks:
        if kind == "unit":
            unit = AssetUnit.objects.select_related("item").get(pk=pk, holder=doc.holder)
            add_line(
                doc,
                user,
                item=unit.item,
                unit=unit,
                source=_source_value(unit.status, unit.holder_id, unit.location_id),
                to_status=to_status,
                qty=1,
            )
        else:
            p = StockPosition.objects.select_related("item").get(pk=pk, holder=doc.holder)
            add_line(
                doc,
                user,
                item=p.item,
                source=_source_value(p.status, p.holder_id, p.location_id),
                to_status=to_status,
                qty=qty,
            )
        added += 1
    return added


# --- reversal (BR-04) ---------------------------------------------------------


@transaction.atomic
def create_reversal(original, user, reason):
    original = StockDocument.objects.select_for_update().get(pk=original.pk)
    if original.status != DocStatus.POSTED:
        raise RuleError("Only posted documents can be reversed.")
    if original.doc_type == DocType.REV:
        raise RuleError("A reversal cannot itself be reversed.")
    existing = StockDocument.objects.filter(reverses=original).exclude(status=DocStatus.CANCELLED).first()
    if existing:
        raise RuleError(f"This document already has a reversal ({existing.display_no}).")
    if not (reason or "").strip():
        raise RuleError("A reason is required for a reversal.")
    StockDocument.objects.filter(reverses=original, status=DocStatus.CANCELLED).update(reverses=None)
    rev = StockDocument.objects.create(
        doc_type=DocType.REV,
        store=original.store,
        doc_date=timezone.localdate(),
        created_by=user,
        reverses=original,
        holder=original.holder,
        reason_text=reason.strip(),
        purpose=f"Reversal of {original.doc_no}",
    )
    for ln in original.lines.order_by("line_no"):
        DocumentLine.objects.create(
            document=rev,
            line_no=ln.line_no,
            item_id=ln.item_id,
            unit_id=ln.unit_id,
            qty=ln.qty,
            from_status=ln.to_status,
            to_status=ln.from_status,
            from_holder_id=ln.to_holder_id,
            to_holder_id=ln.from_holder_id,
            from_location_id=ln.to_location_id,
            to_location_id=ln.from_location_id,
            unit_cost=ln.unit_cost,
            remarks=f"Reverses {original.doc_no} line {ln.line_no}",
        )
    record(
        action="DOC_CREATE",
        module="inventory",
        user=user,
        object_type="stock_document",
        object_id=rev.pk,
        object_repr=rev.display_no,
        after={"doc_type": "REV", "reverses": original.doc_no},
        reason=reason,
    )
    return rev


def next_step(doc):
    """What the main button on a draft does: 'post' or 'submit'."""
    return "submit" if requires_approval(doc.doc_type) else "post"
