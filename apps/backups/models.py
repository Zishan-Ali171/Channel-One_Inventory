from django.conf import settings
from django.db import models


class BackupRun(models.Model):
    """One backup attempt (FR-BAK-05). Rows are kept even after the files are pruned."""

    class Kind(models.TextChoices):
        SCHEDULED = "SCHEDULED", "Nightly"
        MANUAL = "MANUAL", "Back up now"

    class State(models.TextChoices):
        RUNNING = "RUNNING", "Running"
        OK = "OK", "OK"
        FAILED = "FAILED", "Failed"

    kind = models.CharField(max_length=10, choices=Kind.choices)
    state = models.CharField(max_length=8, choices=State.choices, default=State.RUNNING)
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True, blank=True)
    folder = models.CharField(max_length=300, blank=True)
    db_size = models.BigIntegerField(null=True, blank=True)
    db_sha256 = models.CharField(max_length=64, blank=True)
    media_size = models.BigIntegerField(null=True, blank=True)
    media_sha256 = models.CharField(max_length=64, blank=True)
    message = models.CharField(max_length=500, blank=True)
    pruned_at = models.DateTimeField(null=True, blank=True, help_text="Files removed by the retention rule")
    triggered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["-started_at"]

    def __str__(self):
        return f"Backup {self.started_at:%Y-%m-%d %H:%M} ({self.state})"

    @property
    def total_size(self):
        return (self.db_size or 0) + (self.media_size or 0)
