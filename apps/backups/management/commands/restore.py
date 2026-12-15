from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.backups.services import BackupError, restore, verify_folder


class Command(BaseCommand):
    help = (
        "Restore a backup into a NEW database and check it (ledger vs balances, audit chain, counts). "
        "The database in use is never touched; switching to the restored one is a separate, manual step."
    )

    def add_arguments(self, parser):
        parser.add_argument("backup", help="Backup folder (backup-YYYYMMDD-HHMMSS)")
        parser.add_argument("--into", help="Name of the NEW database to create, e.g. cstore_restore_0115")
        parser.add_argument("--confirm", help="Type the same database name again to confirm")
        parser.add_argument("--media-to", help="Empty folder to unpack the attachments into (optional)")
        parser.add_argument("--verify-only", action="store_true", help="Only check the backup files' checksums")

    def handle(self, *args, backup, into=None, confirm=None, media_to=None, verify_only=False, **options):
        manifest, problems = verify_folder(Path(backup))
        if problems:
            raise CommandError("Backup check FAILED: " + "; ".join(problems))
        self.stdout.write(
            f"Backup files match their checksums (made {manifest['created_at']}, version {manifest['app_version']})."
        )
        if verify_only:
            return
        if not into:
            raise CommandError("Give --into <new database name>.")
        if confirm != into:
            raise CommandError("To confirm, repeat the new database name with --confirm.")
        try:
            result = restore(Path(backup), into, Path(media_to) if media_to else None)
        except BackupError as exc:
            raise CommandError(str(exc)) from exc
        f = result["facts"]
        self.stdout.write(
            f"  audit chain: {'OK' if result['audit_ok'] else 'FAILED'} ({result['audit_checked']} entries)"
        )
        self.stdout.write(f"  stock vs ledger: {'OK' if result['reconcile_ok'] else 'DIFFERENCES'}")
        self.stdout.write(
            f"  ledger rows {f['ledger_rows']}, documents {f['documents']}, audit up to #{f['audit_last_id']}"
        )
        if not result["ok"]:
            raise CommandError(
                "Restored database did NOT pass the checks: " + ", ".join(result["mismatches"] or ["see above"])
            )
        self.stdout.write(
            self.style.SUCCESS(
                f"Restore OK into database '{into}'. To use it, follow docs/backup-restore.md "
                "(change the database name "
                "in .env and restart). The current database was not changed."
            )
        )
