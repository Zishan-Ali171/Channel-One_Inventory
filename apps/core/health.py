"""Integrity checks run nightly (Task Scheduler / cron) and on demand from the health page.

Each run is stored as a SystemCheck row and written to the audit log, so the
Super Admin sees the latest result (FR-AUD-05) and nobody can quietly skip one.
"""

import shutil
import time
from datetime import timedelta

from django.conf import settings
from django.db import connection
from django.utils import timezone

from apps.audit.services import record, verify_chain

from .models import SystemCheck

# A nightly check older than this is shown as overdue (same window as FR-BAK-05).
STALE_AFTER = timedelta(hours=26)

POSITIONS_VS_LEDGER = """
WITH ledger AS (
    SELECT item_id, store_id, status, holder_id, location_id, SUM(qty_delta) AS qty
    FROM inventory_ledgerentry GROUP BY 1, 2, 3, 4, 5
)
SELECT COALESCE(p.item_id, l.item_id), COALESCE(p.status, l.status),
       COALESCE(p.holder_id, l.holder_id), COALESCE(p.qty, 0), COALESCE(l.qty, 0)
FROM inventory_stockposition p
FULL OUTER JOIN ledger l
  ON p.item_id = l.item_id AND p.store_id = l.store_id AND p.status = l.status
 AND p.holder_id IS NOT DISTINCT FROM l.holder_id AND p.location_id IS NOT DISTINCT FROM l.location_id
WHERE COALESCE(p.qty, 0) <> COALESCE(l.qty, 0)
"""

UNITS_VS_POSITIONS = """
WITH u AS (
    SELECT item_id, status, holder_id, location_id, COUNT(*) AS n
    FROM masterdata_assetunit WHERE status IS NOT NULL GROUP BY 1, 2, 3, 4
), p AS (
    SELECT p.item_id, p.status, p.holder_id, p.location_id, SUM(p.qty) AS n
    FROM inventory_stockposition p JOIN masterdata_item i ON i.id = p.item_id
    WHERE i.tracking = 'SERIAL' AND p.qty <> 0 GROUP BY 1, 2, 3, 4
)
SELECT COALESCE(u.item_id, p.item_id), COALESCE(u.status, p.status), COALESCE(u.n, 0), COALESCE(p.n, 0)
FROM u FULL OUTER JOIN p
  ON u.item_id = p.item_id AND u.status = p.status
 AND u.holder_id IS NOT DISTINCT FROM p.holder_id AND u.location_id IS NOT DISTINCT FROM p.location_id
WHERE COALESCE(u.n, 0) <> COALESCE(p.n, 0)
"""


def _store(kind, ok, message, details, started, user):
    user = user if user is not None and getattr(user, "is_authenticated", False) else None
    check = SystemCheck.objects.create(
        kind=kind,
        ok=ok,
        message=message[:300],
        details=details,
        checked_at=timezone.now(),
        duration_ms=int((time.monotonic() - started) * 1000),
        triggered_by=user,
    )
    record(
        action="AUDIT_CHAIN_CHECK" if kind == SystemCheck.Kind.AUDIT_CHAIN else "STOCK_RECONCILE",
        module="audit" if kind == SystemCheck.Kind.AUDIT_CHAIN else "inventory",
        user=user,
        username="" if user else "system",
        object_type="system_check",
        object_id=check.pk,
        after={"ok": ok, "message": message, **(details or {})},
        success=ok,
    )
    return check


def run_audit_chain_check(user=None) -> SystemCheck:
    started = time.monotonic()
    ok, checked, bad_id, message = verify_chain()
    if not ok:
        message = f"FAILED at entry #{bad_id} after {checked} good entries: {message}"
    else:
        message = f"{checked} entries verified. {message}"
    return _store(
        SystemCheck.Kind.AUDIT_CHAIN, ok, message, {"checked": checked, "first_bad_id": bad_id}, started, user
    )


def run_reconcile(user=None) -> SystemCheck:
    started = time.monotonic()
    with connection.cursor() as cur:
        cur.execute(POSITIONS_VS_LEDGER)
        pos_diffs = cur.fetchall()
        cur.execute(UNITS_VS_POSITIONS)
        unit_diffs = cur.fetchall()
    ok = not pos_diffs and not unit_diffs
    details = {
        "position_differences": [
            {"item": r[0], "status": r[1], "holder": r[2], "position": r[3], "ledger": r[4]} for r in pos_diffs[:50]
        ],
        "unit_differences": [{"item": r[0], "status": r[1], "units": r[2], "position": r[3]} for r in unit_diffs[:50]],
    }
    message = (
        "Stock positions and units match the ledger."
        if ok
        else f"{len(pos_diffs)} position difference(s) and {len(unit_diffs)} unit difference(s) found."
    )
    return _store(SystemCheck.Kind.RECONCILE, ok, message, details, started, user)


def latest(kind):
    return SystemCheck.objects.filter(kind=kind).first()


def check_state(check):
    """'ok', 'failed', 'stale' or 'never' – drives the colour on the health page and dashboard."""
    if check is None:
        return "never"
    if not check.ok:
        return "failed"
    if timezone.now() - check.checked_at > STALE_AFTER:
        return "stale"
    return "ok"


def alerts():
    """Problems the Super Admin must see on the dashboard."""
    out = []
    for kind in SystemCheck.Kind:
        state = check_state(latest(kind))
        if state == "failed":
            out.append(f"The last {kind.label.lower()} FAILED. Open System health.")
        elif state == "stale":
            out.append(f"The {kind.label.lower()} has not run in the last 26 hours. Is the nightly task running?")
        elif state == "never":
            out.append(f"The {kind.label.lower()} has never run. Set up the nightly task (see docs/operations.md).")
    from apps.backups.services import alerts as backup_alerts

    return out + backup_alerts()


def _disk(path):
    try:
        path.mkdir(parents=True, exist_ok=True)
        usage = shutil.disk_usage(path)
    except OSError:
        return None
    return {
        "free_gb": round(usage.free / 1024**3, 1),
        "total_gb": round(usage.total / 1024**3, 1),
        "free_pct": round(100 * usage.free / usage.total),
    }


def _backup_facts():
    from apps.backups import services

    try:
        services.backup_dir()
        problem = ""
    except services.BackupError as exc:
        problem = str(exc)
    return {"backup_last_ok": services.last_ok(), "backup_problem": problem, "backup_alerts": services.alerts()}


def system_facts():
    """Facts for the health page. Never includes passwords, keys or connection strings."""
    from django.db.migrations.executor import MigrationExecutor

    with connection.cursor() as cur:
        cur.execute("SELECT version(), current_user, current_database(), pg_database_size(current_database())")
        version, db_user, db_name, db_size = cur.fetchone()
    executor = MigrationExecutor(connection)
    pending = executor.migration_plan(executor.loader.graph.leaf_nodes())
    return {
        "app_version": settings.APP_VERSION,
        "settings_module": settings.SETTINGS_MODULE,
        "debug": settings.DEBUG,
        "db_version": version.split(",")[0],
        "db_user": db_user,
        "db_name": db_name,
        "db_size_mb": round(db_size / 1024**2, 1),
        "pending_migrations": [f"{m.app_label}.{m.name}" for m, _ in pending],
        "attachments_disk": _disk(settings.PRIVATE_MEDIA_ROOT),
        "server_time": timezone.localtime(),
        **_backup_facts(),
        "time_zone": settings.TIME_ZONE,
    }
