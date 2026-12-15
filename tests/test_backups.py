"""T-BAK: backup creates a dump + manifest with matching checksums; retention pruning;
restore into a fresh database passes the integrity checks; Super Admin only; no download."""

import json
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.urls import get_resolver, reverse
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.backups import services
from apps.backups.models import BackupRun

from .inventory_helpers import make_item, receive


@pytest.fixture
def dirs(settings, tmp_path):
    settings.BACKUP_DIR = str(tmp_path / "backups")
    media = tmp_path / "media"
    (media / "attachments" / "2026").mkdir(parents=True)
    (media / "attachments" / "2026" / "challan.pdf").write_bytes(b"%PDF-1.4 test")
    settings.PRIVATE_MEDIA_ROOT = media
    return tmp_path


@pytest.mark.parametrize(
    "value, message",
    [
        ("", "not set"),
        ("relative/folder", "full path"),
        ("__BASE__", "application folder"),
        ("__MEDIA__", "attachments"),
    ],
)
def test_backup_dir_must_be_outside_the_app(settings, tmp_path, value, message):
    settings.PRIVATE_MEDIA_ROOT = tmp_path / "media"
    settings.BACKUP_DIR = {
        "__BASE__": str(Path(settings.BASE_DIR) / "backups"),
        "__MEDIA__": str(tmp_path / "media" / "bk"),
    }.get(value, value)
    with pytest.raises(services.BackupError, match=message):
        services.backup_dir()


def _run(day, pk):
    return SimpleNamespace(pk=pk, started_at=timezone.make_aware(datetime(2026, 1, 1, 2, 0)) + timedelta(days=day))


def test_retention_keeps_newest_daily_weekly_monthly():
    runs = [_run(d, d) for d in range(0, 120)]  # one backup a day for 120 days
    keep = services.keep_set(runs, daily=3, weekly=2, monthly=2)
    assert {119, 118, 117} <= keep  # newest 3 days
    assert len(keep) <= 3 + 2 + 2
    assert 0 not in keep
    assert services.keep_set(runs, 0, 0, 0) == set()


@pytest.mark.django_db
def test_failed_backup_is_recorded_and_alerted(settings, client, superadmin):
    settings.BACKUP_DIR = ""
    run = services.run_backup(user=superadmin)
    assert run.state == BackupRun.State.FAILED and "not set" in run.message
    entry = AuditLog.objects.get(action="BACKUP")
    assert entry.success is False
    client.force_login(superadmin)
    assert "Backups are not set up" in client.get(reverse("core:dashboard")).content.decode()


@pytest.mark.django_db
def test_backups_page_super_admin_only(client, make_user, superadmin, dirs):
    client.force_login(make_user(Role.STORE_MANAGER, username="b_mgr"))
    assert client.get(reverse("backups:index")).status_code == 403
    assert client.post(reverse("backups:run")).status_code == 403
    assert not BackupRun.objects.exists()
    client.force_login(superadmin)
    resp = client.post(reverse("backups:run"), follow=True)
    assert "Backup finished" in resp.content.decode()
    run = BackupRun.objects.get()
    assert run.state == BackupRun.State.OK and run.triggered_by == superadmin
    page = client.get(reverse("backups:index")).content.decode()
    assert Path(run.folder).name in page


def test_no_backup_download_route():
    patterns = [str(p.pattern) for p in get_resolver().url_patterns]
    assert not any("download" in p for p in patterns)
    from apps.backups import urls

    assert {p.name for p in urls.urlpatterns} == {"index", "run"}


@pytest.mark.django_db
def test_prune_removes_old_folders_keeps_history(settings, dirs):
    settings.BACKUP_RETENTION_DAILY, settings.BACKUP_RETENTION_WEEKLY, settings.BACKUP_RETENTION_MONTHLY = 2, 0, 0
    root = Path(settings.BACKUP_DIR)
    root.mkdir()
    runs = []
    for d in range(4):
        folder = root / f"backup-2026010{d + 1}-020000"
        folder.mkdir()
        (folder / services.MANIFEST).write_text("{}")
        runs.append(
            BackupRun.objects.create(
                kind="SCHEDULED", state="OK", folder=str(folder), started_at=timezone.now() - timedelta(days=4 - d)
            )
        )
    outside = Path(dirs) / "elsewhere" / "backup-x"
    outside.mkdir(parents=True)
    (outside / services.MANIFEST).write_text("{}")
    stray = BackupRun.objects.create(
        kind="MANUAL", state="OK", folder=str(outside), started_at=timezone.now() - timedelta(days=30)
    )
    removed = services.prune()
    assert sorted(removed) == ["backup-20260101-020000", "backup-20260102-020000", "backup-x"]
    assert [Path(r.folder).exists() for r in runs] == [False, False, True, True]
    assert outside.exists(), "never deletes outside BACKUP_DIR"
    assert BackupRun.objects.count() == 5 and BackupRun.objects.filter(pruned_at__isnull=False).count() == 3
    assert stray.pk in {r.pk for r in BackupRun.objects.filter(pruned_at__isnull=False)}
    assert AuditLog.objects.filter(action="BACKUP_PRUNE").exists()


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_backup_then_restore_into_fresh_database(dirs, make_user):
    admin = make_user(Role.SUPER_ADMIN, username="b_super")
    item = make_item(name="Backup battery")
    receive(admin, item, n=6)
    run = services.run_backup(user=admin)
    assert run.state == BackupRun.State.OK, run.message
    folder = Path(run.folder)
    manifest = json.loads((folder / services.MANIFEST).read_text())
    assert set(manifest["files"]) == {services.DB_FILE, services.MEDIA_FILE}
    assert manifest["files"][services.DB_FILE]["sha256"] == services.sha256(folder / services.DB_FILE) == run.db_sha256
    assert manifest["facts"]["ledger_sum"] == 6
    assert services.verify_folder(folder)[1] == []

    target = f"cstore_restoretest_{uuid.uuid4().hex[:8]}"
    try:
        result = services.restore(folder, target, dirs / "restored-media", user=admin)
        assert result["ok"], result
        assert result["audit_ok"] and result["reconcile_ok"] and result["mismatches"] == []
        assert result["facts"]["ledger_sum"] == 6
        assert (dirs / "restored-media" / "attachments" / "2026" / "challan.pdf").read_bytes() == b"%PDF-1.4 test"
        with pytest.raises(services.BackupError, match="already exists"):
            services.restore(folder, target)
    finally:
        services.drop_database(target)
    assert not services.database_exists(target)
    assert AuditLog.objects.filter(action="RESTORE_TEST", success=True).exists()

    # A damaged backup is refused before anything is created.
    dump = folder / services.DB_FILE
    dump.write_bytes(dump.read_bytes()[:-10])
    with pytest.raises(services.BackupError, match="checksum"):
        services.restore(folder, target + "b")
    assert not services.database_exists(target + "b")


@pytest.mark.django_db
def test_restore_refuses_current_database_and_bad_names(dirs):
    from django.db import connection

    with pytest.raises(services.BackupError, match="NEW database"):
        services.restore(Path(dirs), connection.settings_dict["NAME"])
    with pytest.raises(services.BackupError, match="lower-case"):
        services.restore(Path(dirs), "Drop Table")
    with pytest.raises(services.BackupError, match="MANIFEST"):
        services.restore(Path(dirs), "cstore_never")


@pytest.mark.django_db
def test_backup_and_restore_commands(settings, dirs):
    from io import StringIO

    from django.core.management import call_command
    from django.core.management.base import CommandError

    out = StringIO()
    call_command("backup", "--scheduled", stdout=out)
    run = BackupRun.objects.get()
    assert run.kind == BackupRun.Kind.SCHEDULED and "Backup OK" in out.getvalue()
    call_command("restore", run.folder, "--verify-only", stdout=out)
    assert "match their checksums" in out.getvalue()
    with pytest.raises(CommandError, match="--into"):
        call_command("restore", run.folder, stdout=out)
    with pytest.raises(CommandError, match="confirm"):
        call_command("restore", run.folder, "--into", "cstore_x1", "--confirm", "cstore_x2", stdout=out)
    out = StringIO()
    call_command("restore_check", stdout=out)
    assert json.loads(out.getvalue())["audit_ok"] is True
    settings.BACKUP_DIR = ""
    with pytest.raises(CommandError, match="not set"):
        call_command("backup", stdout=out)
