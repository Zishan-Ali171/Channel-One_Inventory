"""Stock documents, the append-only ledger and current stock positions.

Only `apps.inventory.posting` writes LedgerEntry and StockPosition rows.
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.masterdata.models import AssetUnit, Category, Department, Item, Location, Person, Store, Vendor

from .constants import AdjustmentReason, DocStatus, DocType, IssueKind, Status

USER = settings.AUTH_USER_MODEL


def _user_fk(name):
    return models.ForeignKey(
        USER, null=True, blank=True, on_delete=models.PROTECT, related_name=f"{name}_{{class}}_set+"
    )


class StockDocument(models.Model):
    doc_type = models.CharField(max_length=3, choices=DocType.choices)
    doc_no = models.CharField(max_length=30, null=True, blank=True, unique=True)
    store = models.ForeignKey(Store, on_delete=models.PROTECT)
    doc_date = models.DateField()
    status = models.CharField(max_length=10, choices=DocStatus.choices, default=DocStatus.DRAFT)

    issue_kind = models.CharField(max_length=15, choices=IssueKind.choices, blank=True)
    holder = models.ForeignKey(Person, null=True, blank=True, on_delete=models.PROTECT, related_name="documents")
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.PROTECT)
    destination = models.ForeignKey(
        Location,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        help_text="District, for Out Station",
    )
    expected_return_at = models.DateTimeField(null=True, blank=True)

    vendor = models.ForeignKey(Vendor, null=True, blank=True, on_delete=models.PROTECT)
    reference_no = models.CharField(max_length=60, blank=True, help_text="Challan / invoice number")
    amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)

    purpose = models.TextField(blank=True)
    remarks = models.TextField(blank=True)
    reason_code = models.CharField(max_length=12, choices=AdjustmentReason.choices, blank=True)
    reason_text = models.TextField(blank=True)

    # Maintenance and incident details (MNO / MNI / INC).
    technician = models.CharField(max_length=120, blank=True, help_text="Technician or service centre")
    incident_kind = models.CharField(
        max_length=20, blank=True, choices=[(Status.MISSING, "Missing / lost"), (Status.DAMAGED, "Damaged")]
    )
    occurred_on = models.DateField(null=True, blank=True)
    incident_place = models.CharField(max_length=150, blank=True)
    reporter_name = models.CharField(max_length=120, blank=True)
    videographer_name = models.CharField(max_length=120, blank=True)

    reverses = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT, related_name="reversed_by")
    idempotency_key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)

    created_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    submitted_by = _user_fk("submitted")
    submitted_at = models.DateTimeField(null=True, blank=True)
    approved_by = _user_fk("approved")
    approved_at = models.DateTimeField(null=True, blank=True)
    posted_by = _user_fk("posted")
    posted_at = models.DateTimeField(null=True, blank=True, db_index=True)
    rejected_by = _user_fk("rejected")
    rejected_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True)
    cancelled_by = _user_fk("cancelled")
    cancelled_at = models.DateTimeField(null=True, blank=True)

    is_legacy = models.BooleanField(default=False)
    legacy_ref = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(approved_by__isnull=True) | ~Q(approved_by=F("created_by")), name="doc_no_self_approval"
            ),
            models.CheckConstraint(
                condition=Q(status="POSTED", doc_no__isnull=False, posted_at__isnull=False)
                | (~Q(status="POSTED") & Q(doc_no__isnull=True)),
                name="doc_number_only_when_posted",
            ),
        ]
        indexes = [models.Index(fields=["doc_type", "status"]), models.Index(fields=["holder", "status"])]

    def __str__(self):
        return self.doc_no or f"{self.get_doc_type_display()} draft #{self.pk}"

    @property
    def display_no(self):
        return self.doc_no or f"Draft #{self.pk}"

    @property
    def is_editable(self):
        return self.status == DocStatus.DRAFT


class DocumentLine(models.Model):
    document = models.ForeignKey(StockDocument, on_delete=models.PROTECT, related_name="lines")
    line_no = models.PositiveSmallIntegerField()
    item = models.ForeignKey(Item, on_delete=models.PROTECT)
    unit = models.ForeignKey(AssetUnit, null=True, blank=True, on_delete=models.PROTECT, related_name="lines")
    # For receipts / opening balances of serialized items: the unit is created at posting.
    new_serial = models.CharField(max_length=100, blank=True)
    new_label = models.CharField(max_length=30, blank=True)
    new_asset_tag = models.CharField(max_length=30, blank=True)
    qty = models.PositiveIntegerField()
    from_status = models.CharField(max_length=20, choices=Status.choices, null=True, blank=True)  # noqa: DJ001 NULL = outside the books
    to_status = models.CharField(max_length=20, choices=Status.choices, null=True, blank=True)  # noqa: DJ001 NULL = outside the books
    from_holder = models.ForeignKey(Person, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    to_holder = models.ForeignKey(Person, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    from_location = models.ForeignKey(Location, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    to_location = models.ForeignKey(Location, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    unit_cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    remarks = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ["document", "line_no"]
        constraints = [
            models.UniqueConstraint(fields=["document", "line_no"], name="line_no_unique_per_doc"),
            models.CheckConstraint(condition=Q(qty__gt=0), name="line_qty_positive"),
            models.CheckConstraint(
                condition=Q(from_status__isnull=False) | Q(to_status__isnull=False), name="line_has_a_movement"
            ),
        ]

    def __str__(self):
        return f"{self.document} line {self.line_no}"


class LedgerEntry(models.Model):
    """Append-only: a database trigger blocks UPDATE and DELETE (migration 0002)."""

    document = models.ForeignKey(StockDocument, on_delete=models.PROTECT, related_name="ledger_entries")
    line = models.ForeignKey(DocumentLine, on_delete=models.PROTECT, related_name="ledger_entries")
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="ledger_entries")
    unit = models.ForeignKey(AssetUnit, null=True, blank=True, on_delete=models.PROTECT, related_name="ledger_entries")
    store = models.ForeignKey(Store, on_delete=models.PROTECT)
    status = models.CharField(max_length=20, choices=Status.choices)
    holder = models.ForeignKey(Person, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    location = models.ForeignKey(Location, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    qty_delta = models.IntegerField()
    posted_at = models.DateTimeField(db_index=True)
    posted_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["id"]
        constraints = [models.CheckConstraint(condition=~Q(qty_delta=0), name="ledger_delta_nonzero")]
        indexes = [models.Index(fields=["item", "posted_at"]), models.Index(fields=["holder", "posted_at"])]


class StockPosition(models.Model):
    """Current quantity per (item, store, status, holder, location). Derived from the ledger."""

    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="positions")
    store = models.ForeignKey(Store, on_delete=models.PROTECT)
    status = models.CharField(max_length=20, choices=Status.choices)
    holder = models.ForeignKey(Person, null=True, blank=True, on_delete=models.PROTECT, related_name="positions")
    location = models.ForeignKey(Location, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    qty = models.IntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["item", "store", "status", "holder", "location"],
                nulls_distinct=False,
                name="position_key_unique",
            ),
            models.CheckConstraint(condition=Q(qty__gte=0), name="position_qty_not_negative"),
        ]


class Attachment(models.Model):
    document = models.ForeignKey(StockDocument, on_delete=models.PROTECT, related_name="attachments")
    original_name = models.CharField(max_length=200)
    stored_name = models.CharField(max_length=80, unique=True)
    content_type = models.CharField(max_length=60)
    size = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    uploaded_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["uploaded_at"]


class StockCount(models.Model):
    class State(models.TextChoices):
        OPEN = "OPEN", "Open"
        CLOSED = "CLOSED", "Closed"

    category = models.ForeignKey(Category, on_delete=models.PROTECT)
    store = models.ForeignKey(Store, on_delete=models.PROTECT)
    state = models.CharField(max_length=6, choices=State.choices, default=State.OPEN)
    remarks = models.TextField(blank=True)
    created_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    closed_by = _user_fk("count_closed")
    closed_at = models.DateTimeField(null=True, blank=True)
    adjustment = models.OneToOneField(StockDocument, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    incident = models.OneToOneField(StockDocument, null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-id"]


class StockCountLine(models.Model):
    """Qty items: one line per (item, in-store status). Serial items: one line per unit expected in store."""

    count = models.ForeignKey(StockCount, on_delete=models.CASCADE, related_name="lines")
    item = models.ForeignKey(Item, on_delete=models.PROTECT)
    unit = models.ForeignKey(AssetUnit, null=True, blank=True, on_delete=models.PROTECT)
    status = models.CharField(max_length=20, choices=Status.choices)
    expected = models.IntegerField()
    counted = models.IntegerField(null=True, blank=True)

    class Meta:
        ordering = ["item__summary_row_order", "item__name", "status", "unit__serial_no"]

    @property
    def difference(self):
        return None if self.counted is None else self.counted - self.expected
