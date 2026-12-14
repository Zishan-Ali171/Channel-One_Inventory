"""The only code path that writes audit entries."""

import hashlib
import json
from datetime import UTC

from django.db import connection, transaction
from django.utils import timezone
from django.utils.ipv6 import clean_ipv6_address

from . import context

GENESIS_HASH = "0" * 64
# Arbitrary constant identifying the audit chain's advisory lock.
_CHAIN_LOCK_KEY = 7_341_001

HASHED_FIELDS = (
    "occurred_at",
    "user_id",
    "username",
    "role",
    "ip",
    "user_agent",
    "action",
    "module",
    "object_type",
    "object_id",
    "object_repr",
    "before",
    "after",
    "reason",
    "success",
    "prev_hash",
)


def _canonical(value):
    if hasattr(value, "isoformat"):
        return value.astimezone(UTC).isoformat()
    return value


def _normalise_ip(ip):
    if ip and ":" in ip:
        try:
            return clean_ipv6_address(ip)
        except Exception:  # malformed header value: keep nothing rather than junk
            return None
    return ip or None


def compute_hash(fields: dict) -> str:
    payload = {name: _canonical(fields.get(name)) for name in HASHED_FIELDS}
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _json_safe(data):
    if data is None:
        return None
    # Round-trip through JSON so what we hash equals what PostgreSQL stores.
    return json.loads(json.dumps(data, default=str, sort_keys=True))


def record(
    *,
    action,
    module,
    user=None,
    object_type="",
    object_id="",
    object_repr="",
    before=None,
    after=None,
    reason="",
    success=True,
    username=None,
):
    """Append one audit entry. Safe to call inside or outside a transaction."""
    from .models import AuditLog

    meta = context.current()
    is_user = user is not None and getattr(user, "is_authenticated", False)
    fields = {
        "occurred_at": timezone.now(),
        "user_id": user.pk if is_user else None,
        "username": (user.username if is_user else (username or ""))[:150],
        "role": (getattr(user, "role", "") if is_user else "")[:30],
        "ip": _normalise_ip(meta.get("ip")),
        "user_agent": meta.get("user_agent", ""),
        "action": action,
        "module": module,
        "object_type": object_type,
        "object_id": "" if object_id in (None, "") else str(object_id),
        "object_repr": (object_repr or "")[:200],
        "before": _json_safe(before),
        "after": _json_safe(after),
        "reason": reason or "",
        "success": success,
    }
    with transaction.atomic():
        with connection.cursor() as cur:
            # Serialise writers so the chain never forks.
            cur.execute("SELECT pg_advisory_xact_lock(%s)", [_CHAIN_LOCK_KEY])
        last = AuditLog.objects.order_by("-id").values_list("hash", flat=True).first()
        fields["prev_hash"] = last or GENESIS_HASH
        fields["hash"] = compute_hash(fields)
        return AuditLog.objects.create(**fields)


def verify_chain(batch_size: int = 5000):
    """Return (ok, checked_count, first_bad_id_or_None, message)."""
    from .models import AuditLog

    expected_prev = GENESIS_HASH
    checked = 0
    qs = AuditLog.objects.order_by("id").values(*HASHED_FIELDS, "id", "hash")
    for row in qs.iterator(chunk_size=batch_size):
        if row["prev_hash"] != expected_prev:
            return False, checked, row["id"], "Entry does not follow the previous entry (missing or reordered rows)."
        if compute_hash(row) != row["hash"]:
            return False, checked, row["id"], "Entry content does not match its hash (modified)."
        expected_prev = row["hash"]
        checked += 1
    return True, checked, None, "Audit chain intact."


def model_diff(before_obj: dict, after_obj: dict) -> tuple[dict, dict]:
    """Keep only the fields that changed, for compact before/after records."""
    keys = set(before_obj) | set(after_obj)
    changed = sorted(k for k in keys if before_obj.get(k) != after_obj.get(k))
    return ({k: before_obj.get(k) for k in changed}, {k: after_obj.get(k) for k in changed})
