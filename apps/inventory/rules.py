"""Validation of documents and lines (business rules BR-03 … BR-17).

The same checks run when a line is added to a draft and again, inside the
posting transaction, just before stock changes, so a draft that was valid
yesterday cannot slip through after the data changed.
"""

from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from apps.accounts.models import Role

from .constants import (
    HELD,
    HOLDER_REQUIRED,
    ISSUE_TARGET,
    REASON_REQUIRED,
    RULES,
    DocType,
    IssueKind,
    Status,
    status_label,
)


class RuleError(Exception):
    """A business rule was broken. The message is shown to the user as is."""


def validate_header(doc, user=None):
    today = timezone.localdate()
    if doc.doc_date is None:
        raise RuleError("The document date is required.")
    if doc.doc_date > today:
        raise RuleError("The document date cannot be in the future.")
    if (today - doc.doc_date) > timedelta(days=settings.BACKDATE_MAX_DAYS):
        if user is None or user.role != Role.SUPER_ADMIN:
            raise RuleError(
                f"Documents dated more than {settings.BACKDATE_MAX_DAYS} days ago need a Super Administrator."
            )

    t = doc.doc_type
    if t in HOLDER_REQUIRED and not doc.holder_id:
        raise RuleError("Choose who the items are for (holder).")
    if t == DocType.ISS:
        if not doc.issue_kind:
            raise RuleError("Choose the kind of issue.")
        if not doc.holder.can_receive_items:
            raise RuleError(f"{doc.holder.name} is not active and cannot receive items.")
        if doc.issue_kind in (IssueKind.TEMPORARY, IssueKind.OUT_STATION) and not doc.expected_return_at:
            raise RuleError("Temporary and Out Station issues need an expected return date and time (BR-10/11).")
        if doc.issue_kind == IssueKind.OUT_STATION and not doc.destination_id:
            raise RuleError("Out Station issues need a destination district (BR-11).")
        if doc.issue_kind == IssueKind.CORRESPONDENT and doc.holder.type != "CORRESPONDENT":
            raise RuleError(f"{doc.holder.name} is not registered as a correspondent.")
    if t == DocType.INC:
        if doc.incident_kind not in (Status.MISSING, Status.DAMAGED):
            raise RuleError("Say whether the items are missing or damaged.")
        if not doc.occurred_on or not doc.purpose.strip():
            raise RuleError("An incident needs the date it happened and a description.")
    if t == DocType.MNO and not doc.purpose.strip():
        raise RuleError("Describe the problem being repaired.")
    if t in REASON_REQUIRED and not doc.reason_text.strip():
        raise RuleError("A reason is required for this document type.")
    if t == DocType.ADJ and not doc.reason_code:
        raise RuleError("Choose the reason category for the adjustment.")
    if t == DocType.REV and not doc.reverses_id:
        raise RuleError("A reversal must refer to the original document.")


def expected_target_holder(doc, to_status, from_holder):
    if to_status in HELD:
        return doc.holder
    if to_status == Status.MISSING:
        return from_holder  # kept for the record: who last had it
    return None


def expected_target_location(doc, to_status):
    if to_status == Status.OUT_STATION:
        return doc.destination
    return None


def validate_line(doc, line, item, unit):
    """`line` may be unsaved. Raises RuleError with a plain-language message."""
    t = doc.doc_type
    name = item.name
    if line.qty is None or line.qty <= 0:
        raise RuleError(f"{name}: quantity must be at least 1.")
    from_ok, to_ok = RULES[t]
    if t != DocType.REV:
        if line.from_status not in from_ok:
            raise RuleError(
                f"{name}: a {doc.get_doc_type_display()} cannot take items from “{status_label(line.from_status)}”."
            )
        if line.to_status not in to_ok:
            raise RuleError(
                f"{name}: a {doc.get_doc_type_display()} cannot move items to “{status_label(line.to_status)}”."
            )
    if line.from_status is None and line.to_status is None:
        raise RuleError(f"{name}: the line does not move anything.")
    if t == DocType.ADJ and (line.from_status is None) == (line.to_status is None):
        raise RuleError(f"{name}: an adjustment line either adds to one status or removes from one.")
    if (
        line.from_status == line.to_status
        and line.from_holder_id == line.to_holder_id
        and line.from_location_id == line.to_location_id
    ):
        raise RuleError(f"{name}: from and to are the same.")
    if line.from_status is None and t in (DocType.GRN, DocType.OPN) and not item.is_active:
        raise RuleError(f"{name} is not active, so it cannot be received.")

    # Serialized items: one unit per line (BR-06).
    if item.is_serial:
        if line.qty != 1:
            raise RuleError(f"{name} is serialized: each unit is its own line (quantity 1).")
        if line.from_status is None:
            # A reversal may bring an existing unit back onto the books.
            if t == DocType.REV and unit is not None:
                pass
            elif unit is not None or not (line.new_serial or "").strip():
                raise RuleError(f"{name}: enter the serial number of the unit being added.")
        elif unit is None:
            raise RuleError(f"{name}: choose which unit (serial number).")
        if unit is not None and unit.item_id != item.pk:
            raise RuleError(f"Serial {unit.serial_no} does not belong to {name}.")
    elif unit is not None or (line.new_serial or "").strip():
        raise RuleError(f"{name} is tracked by quantity; serial numbers are not used.")

    # Holder / location rules for both sides.
    for side in ("from", "to"):
        status = getattr(line, f"{side}_status")
        holder_id = getattr(line, f"{side}_holder_id")
        location_id = getattr(line, f"{side}_location_id")
        if status in HELD and not holder_id:
            raise RuleError(f"{name}: “{status_label(status)}” needs a holder.")
        if status not in HELD and status != Status.MISSING and holder_id:
            raise RuleError(f"{name}: “{status_label(status)}” cannot have a holder.")
        if status == Status.OUT_STATION and not location_id:
            raise RuleError(f"{name}: Out Station needs a destination.")
        if status != Status.OUT_STATION and location_id:
            raise RuleError(f"{name}: only Out Station records a location.")

    # Document-specific consistency.
    if t == DocType.ISS:
        target = ISSUE_TARGET[IssueKind(doc.issue_kind)]
        if line.to_status != target or line.to_holder_id != doc.holder_id:
            raise RuleError(f"{name}: line does not match the issue kind or holder.")
        if target == Status.OUT_STATION and line.to_location_id != doc.destination_id:
            raise RuleError(f"{name}: line destination does not match the document.")
    if t == DocType.RET and line.from_holder_id != doc.holder_id:
        raise RuleError(f"{name}: this item is not held by {doc.holder.name}.")
    if t == DocType.INC and line.to_status != doc.incident_kind:
        raise RuleError(f"{name}: line does not match the incident kind.")
    if t == DocType.OPN and line.to_status in HELD and line.to_holder_id != doc.holder_id:
        raise RuleError(f"{name}: opening balances for held items use the document's holder.")
