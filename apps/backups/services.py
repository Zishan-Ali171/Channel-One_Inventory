"""Backup and restore (FR-BAK-01..05, architecture section 9).

A backup is a folder  BACKUP_DIR/backup-YYYYMMDD-HHMMSS/  containing
  database.dump     pg_dump custom format (all tables, grants and triggers)
  attachments.zip   the private attachments folder
  MANIFEST.json     checksums, sizes, app version, migrations and integrity facts

BACKUP_DIR must be outside the project and the attachments folder. Nothing here
serves backup files over the web. Database passwords are handed to pg_dump /
pg_restore through the PGPASSWORD environment variable, never on the command line
and never in logs or messages.
"""

import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from datetime import timedelta
from pathlib import Path

import environ
from django.conf import settings
from django.db import connection
from django.utils import timezone

from apps.audit.services import record

from .models import BackupRun

MANIFEST = "MANIFEST.json"
DB_FILE = "database.dump"
MEDIA_FILE = "attachments.zip"
STALE_AFTER = timedelta(hours=26)
LOCK_KEY = 72_710_001  # pg advisory lock: one backup at a time
TIMEOUT = 60 * 30


class BackupError(Exception):
    """A problem with plain-language text safe to show the Super Admin."""


# --- configuration -------------------------------------------------------------------------


def backup_dir() -> Path:
    raw = settings.BACKUP_DIR
    if not raw:
        raise BackupError("BACKUP_DIR is not set in .env. Backups are not set up.")
    path = Path(raw)
    if not path.is_absolute():
        raise BackupError("BACKUP_DIR must be a full path, e.g. E:\\cstore-backups.")
    path = path.resolve()
    for forbidden, label in (
        (settings.BASE_DIR, "the application folder"),
        (settings.PRIVATE_MEDIA_ROOT, "the attachments folder"),
    ):
        forbidden = Path(forbidden).resolve()
        if path == forbidden or forbidden in path.parents or path in forbidden.parents:
            raise BackupError(f"BACKUP_DIR must not be inside (or contain) {label}.")
    return path


def pg_tool(name: str) -> str:
    """Find pg_dump / pg_restore: PG_BIN_DIR, then PATH, then the usual Windows install folder."""
    exe = name + (".exe" if os.name == "nt" else "")
    if settings.PG_BIN_DIR:
        candidate = Path(settings.PG_BIN_DIR) / exe
        if candidate.is_file():
            return str(candidate)
    found = shutil.which(name)
    if found:
        return found
    if os.name == "nt":
        hits = sorted(
            glob.glob(rf"C:\Program Files\PostgreSQL\*\bin\{exe}"),
            key=lambda p: int(Path(p).parts[-3]) if Path(p).parts[-3].isdigit() else 0,
        )
        if hits:
            return hits[-1]
    raise BackupError(f"{name} was not found. Set PG_BIN_DIR in .env to PostgreSQL's bin folder.")


def _credentials(dbname=None):
    """Connection settings for pg_dump/pg_restore: the backup (owner) role, current database by default."""
    cfg = environ.Env.db_url_config(settings.BACKUP_DATABASE_URL)
    env = {**os.environ, "PGPASSWORD": str(cfg.get("PASSWORD") or "")}
    args = ["-h", str(cfg.get("HOST") or "localhost"), "-p", str(cfg.get("PORT") or 5432), "-U", str(cfg["USER"])]
    return args, env, dbname or connection.settings_dict["NAME"], cfg


def _run(cmd, env, what):
    try:
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=TIMEOUT, check=False)  # noqa: S603
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise BackupError(f"{what} could not run: {exc.__class__.__name__}") from exc
    if proc.returncode != 0:
        # pg tools never print the password; keep only the last lines.
        tail = " ".join((proc.stderr or proc.stdout or "").strip().splitlines()[-3:])
        raise BackupError(f"{what} failed: {tail[:300]}")
    return proc


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


# --- facts recorded in the manifest and compared after a restore ----------------------------


def integrity_facts():
    from apps.audit.models import AuditLog

    with connection.cursor() as cur:
        cur.execute("SELECT COUNT(*), COALESCE(SUM(qty_delta), 0) FROM inventory_ledgerentry")
        ledger_rows, ledger_sum = cur.fetchone()
        cur.execute("SELECT COUNT(*) FROM inventory_stockdocument")
        documents = cur.fetchone()[0]
        cur.execute("SELECT app, name FROM django_migrations ORDER BY app, name")
        migrations = [f"{a}.{n}" for a, n in cur.fetchall()]
    last = AuditLog.objects.order_by("-id").values("id", "hash").first()
    return {
        "ledger_rows": ledger_rows,
        "ledger_sum": int(ledger_sum),
        "documents": documents,
        "audit_last_id": last["id"] if last else None,
        "audit_last_hash": last["hash"] if last else None,
        "migrations": len(migrations),
        "last_migration": migrations[-1] if migrations else None,
    }


# --- backup -----------------------------------------------------------------------------------


def _zip_media(target: Path):
    root = Path(settings.PRIVATE_MEDIA_ROOT)
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if root.is_dir():
            for p in sorted(root.rglob("*")):
                if p.is_file():
                    zf.write(p, p.relative_to(root).as_posix())


def run_backup(*, user=None, kind=BackupRun.Kind.MANUAL) -> BackupRun:
    """Make one backup. Always returns the BackupRun (state OK or FAILED); failures are audited."""
    user = user if user is not None and getattr(user, "is_authenticated", False) else None
    run = BackupRun.objects.create(kind=kind, started_at=timezone.now(), triggered_by=user)
    folder = None
    with connection.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_lock(%s)", [LOCK_KEY])
        got_lock = cur.fetchone()[0]
    try:
        if not got_lock:
            raise BackupError("Another backup is running. Try again in a few minutes.")
        root = backup_dir()
        root.mkdir(parents=True, exist_ok=True)
        stamp = timezone.localtime(run.started_at)
        folder = root / f"backup-{stamp:%Y%m%d-%H%M%S}"
        n = 1
        while folder.exists():
            n += 1
            folder = root / f"backup-{stamp:%Y%m%d-%H%M%S}-{n}"
        folder.mkdir()
        facts = integrity_facts()  # before the dump; the dump is a consistent snapshot at or after this point
        args, env, dbname, _cfg = _credentials()
        _run([pg_tool("pg_dump"), *args, "-Fc", "-Z", "6", "-f", str(folder / DB_FILE), dbname], env, "pg_dump")
        _zip_media(folder / MEDIA_FILE)
        manifest = {
            "format": 1,
            "created_at": timezone.localtime(run.started_at).isoformat(),
            "app_version": settings.APP_VERSION,
            "database": dbname,
            "files": {
                name: {"size": (folder / name).stat().st_size, "sha256": sha256(folder / name)}
                for name in (DB_FILE, MEDIA_FILE)
            },
            "facts": facts,
        }
        (folder / MANIFEST).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        run.state = BackupRun.State.OK
        run.folder = str(folder)
        run.db_size, run.db_sha256 = manifest["files"][DB_FILE]["size"], manifest["files"][DB_FILE]["sha256"]
        run.media_size, run.media_sha256 = (
            manifest["files"][MEDIA_FILE]["size"],
            manifest["files"][MEDIA_FILE]["sha256"],
        )
        run.message = (
            f"{facts['ledger_rows']} ledger rows, {facts['documents']} documents, "
            f"audit up to #{facts['audit_last_id']}."
        )
    except BackupError as exc:
        run.state, run.message = BackupRun.State.FAILED, str(exc)[:500]
        if folder is not None and folder.exists():
            shutil.rmtree(folder, ignore_errors=True)  # never leave a half-written backup that looks complete
    finally:
        if got_lock:
            with connection.cursor() as cur:
                cur.execute("SELECT pg_advisory_unlock(%s)", [LOCK_KEY])
    run.finished_at = timezone.now()
    run.save()
    record(
        action="BACKUP",
        module="backups",
        user=user,
        username="" if user else "system",
        object_type="backup_run",
        object_id=run.pk,
        object_repr=Path(run.folder).name if run.folder else "",
        after={"state": run.state, "kind": run.kind, "size": run.total_size, "message": run.message},
        success=run.state == BackupRun.State.OK,
    )
    if run.state == BackupRun.State.OK:
        prune()
    return run


# --- retention ----------------------------------------------------------------------------------


def keep_set(runs, daily, weekly, monthly):
    """Which successful runs to keep: newest per day / ISO week / month, for the configured counts."""
    keep, days, weeks, months = set(), [], [], []
    for r in sorted(runs, key=lambda r: r.started_at, reverse=True):
        local = timezone.localtime(r.started_at)
        for bucket, seen, limit in (
            (local.date(), days, daily),
            (local.isocalendar()[:2], weeks, weekly),
            ((local.year, local.month), months, monthly),
        ):
            if bucket not in seen and len(seen) < limit:
                seen.append(bucket)
                keep.add(r.pk)
    return keep


def prune(now=None):
    """Delete backup folders that fall outside the retention rule. History rows stay."""
    runs = list(BackupRun.objects.filter(state=BackupRun.State.OK, pruned_at__isnull=True))
    keep = keep_set(
        runs, settings.BACKUP_RETENTION_DAILY, settings.BACKUP_RETENTION_WEEKLY, settings.BACKUP_RETENTION_MONTHLY
    )
    try:
        root = backup_dir()
    except BackupError:
        return []
    removed = []
    for r in runs:
        if r.pk in keep:
            continue
        folder = Path(r.folder)
        # Only folders this system made, directly inside BACKUP_DIR.
        if folder.parent.resolve() == root and folder.name.startswith("backup-") and (folder / MANIFEST).is_file():
            shutil.rmtree(folder)
        r.pruned_at = now or timezone.now()
        r.save(update_fields=["pruned_at"])
        removed.append(folder.name)
    if removed:
        record(
            action="BACKUP_PRUNE",
            module="backups",
            username="system",
            object_type="backup_run",
            after={"removed": removed},
        )
    return removed


# --- status --------------------------------------------------------------------------------------


def last_ok():
    return BackupRun.objects.filter(state=BackupRun.State.OK).first()


def alerts():
    try:
        backup_dir()
    except BackupError as exc:
        return [str(exc)]
    last = BackupRun.objects.exclude(state=BackupRun.State.RUNNING).first()
    ok = last_ok()
    out = []
    if last and last.state == BackupRun.State.FAILED:
        out.append(f"The last backup FAILED: {last.message}")
    if ok is None:
        out.append("There is no successful backup yet. Open Backups and press Back up now.")
    elif timezone.now() - ok.started_at > STALE_AFTER:
        out.append("The last successful backup is more than 26 hours old. Is the nightly task running?")
    return out


def disk(path=None):
    try:
        root = path or backup_dir()
        usage = shutil.disk_usage(root if root.exists() else root.anchor)
    except (BackupError, OSError):
        return None
    return {"free_gb": round(usage.free / 1024**3, 1), "total_gb": round(usage.total / 1024**3, 1)}


# --- verify / restore (command line only) ----------------------------------------------------------


def verify_folder(folder: Path):
    """Return (manifest, problems)."""
    folder = Path(folder)
    mf = folder / MANIFEST
    if not mf.is_file():
        return None, [f"{folder} has no {MANIFEST}: not a backup made by this system."]
    manifest = json.loads(mf.read_text(encoding="utf-8"))
    problems = []
    for name, meta in manifest.get("files", {}).items():
        p = folder / name
        if not p.is_file():
            problems.append(f"missing: {name}")
        elif p.stat().st_size != meta["size"] or sha256(p) != meta["sha256"]:
            problems.append(f"changed or damaged: {name}")
    return manifest, problems


def _admin_connect(cfg):
    import psycopg

    return psycopg.connect(
        host=cfg.get("HOST") or "localhost",
        port=cfg.get("PORT") or 5432,
        user=cfg["USER"],
        password=cfg.get("PASSWORD") or "",
        dbname="postgres",
        autocommit=True,
    )


def database_exists(name) -> bool:
    _args, _env, _db, cfg = _credentials()
    with _admin_connect(cfg) as conn:
        return conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", [name]).fetchone() is not None


def drop_database(name):
    """Only for tests and for cleaning up a failed restore target."""
    from psycopg import sql

    _args, _env, _db, cfg = _credentials()
    if name == connection.settings_dict["NAME"]:
        raise BackupError("Refusing to drop the database in use.")
    with _admin_connect(cfg) as conn:
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))


def restore(folder: Path, into: str, media_to: Path | None = None, *, user=None):
    """Restore a backup into a NEW database and check it. Never touches the database in use."""
    import re

    from psycopg import sql

    if not re.fullmatch(r"[a-z][a-z0-9_]{2,62}", into):
        raise BackupError("Use a new database name of lower-case letters, digits and _ (e.g. cstore_restore_0115).")
    if into == connection.settings_dict["NAME"]:
        raise BackupError("Restore into a NEW database, never the one in use.")
    manifest, problems = verify_folder(folder)
    if problems:
        raise BackupError("The backup failed its checksum check: " + "; ".join(problems))
    if media_to is not None and Path(media_to).exists() and any(Path(media_to).iterdir()):
        raise BackupError(f"{media_to} is not empty. Give an empty or new folder for the attachments.")
    args, env, _db, cfg = _credentials()
    with _admin_connect(cfg) as conn:
        if conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", [into]).fetchone():
            raise BackupError(f"Database {into} already exists. Choose a new name.")
        conn.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0 ENCODING 'UTF8'").format(sql.Identifier(into)))
    try:
        _run(
            [pg_tool("pg_restore"), *args, "--no-owner", "--exit-on-error", "-d", into, str(Path(folder) / DB_FILE)],
            env,
            "pg_restore",
        )
        result = check_restored(into, cfg)
    except BackupError:
        drop_database(into)
        raise
    expected = manifest["facts"]
    mismatches = [
        k
        for k in ("ledger_rows", "ledger_sum", "documents", "audit_last_id", "audit_last_hash")
        if result["facts"].get(k) != expected.get(k)
    ]
    if media_to is not None:
        Path(media_to).mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(Path(folder) / MEDIA_FILE) as zf:
            for member in zf.namelist():
                target = (Path(media_to) / member).resolve()
                if Path(media_to).resolve() not in target.parents:
                    raise BackupError("The attachments archive contains an unsafe path.")
            zf.extractall(media_to)
    ok = result["audit_ok"] and result["reconcile_ok"] and not mismatches
    record(
        action="RESTORE_TEST" if ok else "RESTORE_TEST_FAILED",
        module="backups",
        user=user,
        username="" if user else "system",
        object_repr=Path(folder).name,
        after={
            "into": into,
            "audit_ok": result["audit_ok"],
            "reconcile_ok": result["reconcile_ok"],
            "mismatches": mismatches,
        },
        success=ok,
    )
    return {"ok": ok, "mismatches": mismatches, **result}


def check_restored(dbname, cfg=None):
    """Run the integrity checks inside the restored database, in a separate read-only process."""
    url = environ.Env.db_url_config(settings.BACKUP_DATABASE_URL)
    target = _url(url, dbname)
    # Both variables point at the restored database, whichever settings module the process loads.
    env = {**os.environ, "USE_OWNER_DB": "0", "DATABASE_URL": target, "DATABASE_OWNER_URL": target}
    proc = _run([sys.executable, str(Path(settings.BASE_DIR) / "manage.py"), "restore_check"], env, "Integrity check")
    try:
        return json.loads(proc.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError) as exc:
        raise BackupError("The integrity check did not report a result.") from exc


def _url(cfg, dbname):
    from urllib.parse import quote

    return (
        f"postgres://{quote(str(cfg['USER']))}:{quote(str(cfg.get('PASSWORD') or ''))}"
        f"@{cfg.get('HOST') or 'localhost'}:{cfg.get('PORT') or 5432}/{dbname}"
    )
