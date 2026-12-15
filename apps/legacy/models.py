"""Read-only copies of the old Excel data (Phase 1 plan, section H, steps 4–5).

Neither table ever changes stock: balances come only from the posted Opening
balance. They exist so old records stay searchable after the Excel files are frozen.
Rows are written only by `manage.py legacy_load`.
"""

from django.db import models


class LegacySnapshot(models.Model):
    """One old daily sheet: a Daily Summary day or a Memory Card day."""

    class Kind(models.TextChoices):
        DAILY_SUMMARY = "DAILY_SUMMARY", "Daily Summary"
        MEMORY_CARD = "MEMORY_CARD", "Memory Card report"

    kind = models.CharField(max_length=15, choices=Kind.choices)
    snapshot_date = models.DateField(null=True, blank=True, db_index=True)
    source_ref = models.CharField(max_length=250, unique=True, help_text="file › sheet")
    data = models.JSONField()
    loaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-snapshot_date", "source_ref"]

    def __str__(self):
        return f"{self.get_kind_display()} {self.snapshot_date or '?'}"


class LegacyRecord(models.Model):
    """One row of an old register, kept with its original text (decision 15 Dec 2026)."""

    class Kind(models.TextChoices):
        RECEIPT = "RECEIPT", "Received register"
        ISSUE_FIXED = "ISSUE_FIXED", "Issue register (permanent)"
        ISSUE_TEMPORARY = "ISSUE_TEMP", "Issue register (temporary)"
        CUSTODY = "CUSTODY", "Correspondent / bureau sheet"
        SATELLITE = "SATELLITE", "Satellite receiver issue"
        MAINTENANCE = "MAINTENANCE", "Maintenance report"
        LOST_DAMAGE = "LOST_DAMAGE", "Lost & damage list"

    kind = models.CharField(max_length=12, choices=Kind.choices, db_index=True)
    record_date = models.DateField(null=True, blank=True, db_index=True)
    date_text = models.CharField(max_length=60, blank=True, help_text="As written in Excel")
    item_text = models.CharField(max_length=250, blank=True)
    model_text = models.CharField(max_length=150, blank=True)
    serial_text = models.CharField(max_length=150, blank=True, db_index=True)
    qty = models.IntegerField(null=True, blank=True)
    qty_text = models.CharField(max_length=60, blank=True)
    person_text = models.CharField(max_length=150, blank=True)
    designation_text = models.CharField(max_length=120, blank=True)
    department_text = models.CharField(max_length=120, blank=True)
    location_text = models.CharField(max_length=150, blank=True)
    vendor_text = models.CharField(max_length=150, blank=True)
    reference_text = models.CharField(max_length=100, blank=True, help_text="Challan / invoice no.")
    amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    returned_by_text = models.CharField(max_length=150, blank=True)
    returned_date = models.DateField(null=True, blank=True)
    remarks = models.TextField(blank=True)
    group_text = models.CharField(max_length=150, blank=True, help_text="Sheet or section name")
    source_ref = models.CharField(max_length=250, unique=True, help_text="file › sheet › row")
    raw = models.JSONField()
    issues = models.JSONField(default=list, help_text="Data problems found while reading")
    matched_item = models.ForeignKey(
        "masterdata.Item", null=True, blank=True, on_delete=models.PROTECT, related_name="legacy_records"
    )
    matched_person = models.ForeignKey(
        "masterdata.Person", null=True, blank=True, on_delete=models.PROTECT, related_name="legacy_records"
    )
    loaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["record_date", "source_ref"]

    def __str__(self):
        return f"{self.get_kind_display()}: {self.item_text[:40]} ({self.source_ref})"
