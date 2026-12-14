"""One-click memory card issue and return (FR-VW-06).

These build ordinary Issue / Return documents and post them through the same
posting service, so every rule and the audit trail still apply.
"""

from django.db import transaction

from . import documents, posting
from .constants import DocType, IssueKind, Status


@transaction.atomic
def issue_unit(unit, holder, user, expected_return_at, purpose=""):
    doc = documents.create_draft(
        DocType.ISS,
        user,
        issue_kind=IssueKind.TEMPORARY,
        holder=holder,
        expected_return_at=expected_return_at,
        purpose=purpose,
    )
    documents.add_line(doc, user, item=unit.item, unit=unit, to_status=Status.ISSUED)
    return posting.post(doc.pk, user)


@transaction.atomic
def return_unit(unit, user, to_status=Status.IN_HAND):
    doc = documents.create_draft(DocType.RET, user, holder=unit.holder)
    documents.add_returns(doc, user, [("unit", unit.pk, 1, to_status)])
    return posting.post(doc.pk, user)
