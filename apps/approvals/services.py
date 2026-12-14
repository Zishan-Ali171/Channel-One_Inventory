"""Approval flow (BR-13/14): Draft → Submitted → Approved → Posted, or Rejected."""

from django.db import transaction
from django.utils import timezone

from apps.accounts.permissions import has_cap
from apps.audit.services import record
from apps.inventory.constants import DocStatus
from apps.inventory.documents import precheck
from apps.inventory.models import StockDocument
from apps.inventory.posting import capability_for, post, requires_approval
from apps.inventory.rules import RuleError

from .models import ApprovalDecision


def submit(doc, user):
    with transaction.atomic():
        doc = StockDocument.objects.select_for_update().get(pk=doc.pk)
        if doc.status != DocStatus.DRAFT:
            raise RuleError("Only drafts can be submitted.")
        if not requires_approval(doc.doc_type):
            raise RuleError("This document type does not need approval; post it directly.")
        if not has_cap(user, capability_for(doc.doc_type)):
            raise RuleError("You do not have permission for this document type.")
        precheck(doc, user)
        doc.status = DocStatus.SUBMITTED
        doc.submitted_by = user
        doc.submitted_at = timezone.now()
        doc.save(update_fields=["status", "submitted_by", "submitted_at"])
        record(
            action="DOC_SUBMIT",
            module="approvals",
            user=user,
            object_type="stock_document",
            object_id=doc.pk,
            object_repr=doc.display_no,
        )
        return doc


def approve(doc, user, comment=""):
    """Approve and post in one transaction. If posting fails, nothing changes."""
    try:
        with transaction.atomic():
            doc = StockDocument.objects.select_for_update().get(pk=doc.pk)
            _check_decider(doc, user)
            doc.status = DocStatus.APPROVED
            doc.approved_by = user
            doc.approved_at = timezone.now()
            doc.save(update_fields=["status", "approved_by", "approved_at"])
            ApprovalDecision.objects.create(document=doc, decision="APPROVED", decided_by=user, comment=comment)
            record(
                action="DOC_APPROVE",
                module="approvals",
                user=user,
                object_type="stock_document",
                object_id=doc.pk,
                object_repr=doc.display_no,
                reason=comment,
            )
            return post(doc.pk, user, via_approval=True)
    except RuleError as exc:
        record(
            action="DOC_APPROVE",
            module="approvals",
            user=user,
            object_type="stock_document",
            object_id=doc.pk,
            object_repr=str(doc),
            reason=str(exc),
            success=False,
        )
        raise


def reject(doc, user, reason):
    if not (reason or "").strip():
        raise RuleError("Give a reason for the rejection.")
    with transaction.atomic():
        doc = StockDocument.objects.select_for_update().get(pk=doc.pk)
        _check_decider(doc, user)
        doc.status = DocStatus.REJECTED
        doc.rejected_by = user
        doc.rejected_at = timezone.now()
        doc.rejection_reason = reason.strip()
        doc.save(update_fields=["status", "rejected_by", "rejected_at", "rejection_reason"])
        ApprovalDecision.objects.create(document=doc, decision="REJECTED", decided_by=user, comment=reason.strip())
        record(
            action="DOC_REJECT",
            module="approvals",
            user=user,
            object_type="stock_document",
            object_id=doc.pk,
            object_repr=doc.display_no,
            reason=reason.strip(),
        )
        return doc


def _check_decider(doc, user):
    if doc.status != DocStatus.SUBMITTED:
        raise RuleError("Only documents waiting for approval can be approved or rejected.")
    if not has_cap(user, "approve"):
        raise RuleError("You do not have the Approver permission.")
    if doc.created_by_id == user.pk:
        raise RuleError("You cannot approve or reject a document you created (BR-14).")
