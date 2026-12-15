from django.db import connection, models


class Sequence(models.Model):
    """Gap-free counters (document numbers, item codes).

    `next_value` increments inside the caller's transaction, so a number is
    only used if the transaction commits; a failed posting leaves no gap.
    """

    key = models.CharField(max_length=60, unique=True)
    last_value = models.PositiveBigIntegerField(default=0)

    def __str__(self):
        return f"{self.key}={self.last_value}"


class SystemCheck(models.Model):
    """Result of one integrity check (FR-AUD-05, task 4.8), shown on the health page."""

    class Kind(models.TextChoices):
        AUDIT_CHAIN = "AUDIT_CHAIN", "Audit chain check"
        RECONCILE = "RECONCILE", "Stock reconciliation"

    kind = models.CharField(max_length=20, choices=Kind.choices)
    ok = models.BooleanField()
    message = models.CharField(max_length=300)
    details = models.JSONField(null=True, blank=True)
    checked_at = models.DateTimeField(db_index=True)
    duration_ms = models.PositiveIntegerField(default=0)
    # Empty for the scheduled (nightly) run.
    triggered_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-checked_at"]
        indexes = [models.Index(fields=["kind", "-checked_at"])]

    def __str__(self):
        return f"{self.kind} {'OK' if self.ok else 'FAILED'} {self.checked_at:%Y-%m-%d %H:%M}"


def next_value(key: str) -> int:
    with connection.cursor() as cur:
        cur.execute(
            "INSERT INTO core_sequence (key, last_value) VALUES (%s, 1) "
            "ON CONFLICT (key) DO UPDATE SET last_value = core_sequence.last_value + 1 "
            "RETURNING last_value",
            [key],
        )
        return cur.fetchone()[0]
