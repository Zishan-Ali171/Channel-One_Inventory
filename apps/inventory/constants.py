"""Statuses, document types and the movement rules (SRS §4 and §6.3)."""

from django.db import models


class Status(models.TextChoices):
    IN_HAND = "IN_HAND", "In Hand"
    STOCK = "STOCK", "Stock"
    ISSUED = "ISSUED", "Issue"
    WITH_CORRESPONDENT = "WITH_CORRESPONDENT", "Correspondent"
    OUT_STATION = "OUT_STATION", "Out Station"
    IN_MAINTENANCE = "IN_MAINTENANCE", "MNT/Servicing"
    MISSING = "MISSING", "Missing"
    DAMAGED = "DAMAGED", "Damage"
    WRITTEN_OFF = "WRITTEN_OFF", "Written off"


S = Status
# Statuses that need a holder (the person who has the item).
HELD = (S.ISSUED, S.WITH_CORRESPONDENT, S.OUT_STATION)
# Statuses counted in "Total Qty" (BR-01): everything except written off.
ACTIVE = (S.IN_HAND, S.STOCK, S.ISSUED, S.WITH_CORRESPONDENT, S.OUT_STATION, S.IN_MAINTENANCE, S.MISSING, S.DAMAGED)
IN_STORE = (S.IN_HAND, S.STOCK, S.DAMAGED)
# Colour class used everywhere (matches the wireframes).
STATUS_PILL = {
    S.IN_HAND: "g",
    S.STOCK: "b",
    S.ISSUED: "a",
    S.WITH_CORRESPONDENT: "a",
    S.OUT_STATION: "a",
    S.IN_MAINTENANCE: "p",
    S.MISSING: "r",
    S.DAMAGED: "r",
    S.WRITTEN_OFF: "x",
}


class DocType(models.TextChoices):
    OPN = "OPN", "Opening balance"
    GRN = "GRN", "Receipt"
    ISS = "ISS", "Issue"
    RET = "RET", "Return"
    MOV = "MOV", "Status change"
    MNO = "MNO", "Maintenance out"
    MNI = "MNI", "Maintenance in"
    INC = "INC", "Incident (missing / damaged)"
    RCV = "RCV", "Recovery"
    WOF = "WOF", "Write-off"
    ADJ = "ADJ", "Adjustment"
    REV = "REV", "Reversal"


class DocStatus(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    SUBMITTED = "SUBMITTED", "Waiting for approval"
    APPROVED = "APPROVED", "Approved"
    POSTED = "POSTED", "Posted"
    REJECTED = "REJECTED", "Rejected"
    CANCELLED = "CANCELLED", "Cancelled"


class IssueKind(models.TextChoices):
    PERMANENT = "PERMANENT", "Permanent (until the employee leaves)"
    TEMPORARY = "TEMPORARY", "Temporary (short loan / daily card)"
    CORRESPONDENT = "CORRESPONDENT", "District correspondent"
    OUT_STATION = "OUT_STATION", "Out Station (team outside Dhaka)"


ISSUE_TARGET = {
    IssueKind.PERMANENT: S.ISSUED,
    IssueKind.TEMPORARY: S.ISSUED,
    IssueKind.CORRESPONDENT: S.WITH_CORRESPONDENT,
    IssueKind.OUT_STATION: S.OUT_STATION,
}


class AdjustmentReason(models.TextChoices):
    COUNT = "COUNT", "Physical count difference"
    CORRECTION = "CORRECTION", "Data correction"
    OTHER = "OTHER", "Other"


# Allowed (from, to) statuses per document type. None = stock enters/leaves the books.
RULES = {
    DocType.OPN: (
        (None,),
        (S.IN_HAND, S.STOCK, S.ISSUED, S.WITH_CORRESPONDENT, S.OUT_STATION, S.IN_MAINTENANCE, S.MISSING, S.DAMAGED),
    ),
    DocType.GRN: ((None,), (S.IN_HAND, S.STOCK)),
    DocType.ISS: ((S.IN_HAND, S.STOCK), (S.ISSUED, S.WITH_CORRESPONDENT, S.OUT_STATION)),
    DocType.RET: (HELD, (S.IN_HAND, S.STOCK, S.DAMAGED, S.IN_MAINTENANCE)),
    DocType.MOV: ((S.IN_HAND, S.STOCK), (S.IN_HAND, S.STOCK)),
    DocType.MNO: ((S.IN_HAND, S.STOCK, S.DAMAGED), (S.IN_MAINTENANCE,)),
    DocType.MNI: ((S.IN_MAINTENANCE,), (S.IN_HAND, S.STOCK, S.DAMAGED)),
    DocType.INC: (tuple(s for s in ACTIVE), (S.MISSING, S.DAMAGED)),
    DocType.RCV: ((S.MISSING,), (S.IN_HAND, S.DAMAGED)),
    DocType.WOF: ((S.MISSING, S.DAMAGED), (S.WRITTEN_OFF,)),
    DocType.ADJ: ((None, *ACTIVE), (None, *ACTIVE)),
    DocType.REV: ((None, *Status.values), (None, *Status.values)),  # checked against the original instead
}

# Document types that need a holder on the header.
HOLDER_REQUIRED = (DocType.ISS, DocType.RET)
REASON_REQUIRED = (DocType.WOF, DocType.ADJ, DocType.REV)


def status_label(value):
    return Status(value).label if value else "—"
