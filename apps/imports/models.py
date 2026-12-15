from django.conf import settings
from django.db import models


class ImportBatch(models.Model):
    """One uploaded workbook (FR-IMP-02): upload → preview → confirm.

    The parsed rows are kept here, so "confirm" imports exactly what was
    previewed, and nobody can swap the file between the two steps.
    """

    class Kind(models.TextChoices):
        ITEMS = "ITEMS", "Items"
        UNITS = "UNITS", "Unit details (serials)"
        PEOPLE = "PEOPLE", "People"
        VENDORS = "VENDORS", "Vendors"
        OPENING = "OPENING", "Opening balances"

    class State(models.TextChoices):
        PREVIEW = "PREVIEW", "Waiting for confirmation"
        IMPORTED = "IMPORTED", "Imported"
        DISCARDED = "DISCARDED", "Discarded"

    kind = models.CharField(max_length=10, choices=Kind.choices)
    state = models.CharField(max_length=10, choices=State.choices, default=State.PREVIEW)
    file_name = models.CharField(max_length=200)
    sha256 = models.CharField(max_length=64)
    rows = models.JSONField(default=list)  # [{"row": n, "values": {...}, "errors": [...]}]
    result = models.JSONField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return f"{self.get_kind_display()} import #{self.pk}"

    @property
    def error_rows(self):
        return sum(1 for r in self.rows if r["errors"])

    @property
    def valid_rows(self):
        return len(self.rows) - self.error_rows
