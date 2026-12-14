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


def next_value(key: str) -> int:
    with connection.cursor() as cur:
        cur.execute(
            "INSERT INTO core_sequence (key, last_value) VALUES (%s, 1) "
            "ON CONFLICT (key) DO UPDATE SET last_value = core_sequence.last_value + 1 "
            "RETURNING last_value",
            [key],
        )
        return cur.fetchone()[0]
