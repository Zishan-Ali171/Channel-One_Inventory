from django.core.management.base import BaseCommand, CommandError

from apps.backups.models import BackupRun
from apps.backups.services import run_backup


class Command(BaseCommand):
    help = "Back up the database and attachments to BACKUP_DIR (nightly task: --scheduled)."

    def add_arguments(self, parser):
        parser.add_argument("--scheduled", action="store_true", help="Mark the run as the nightly backup")

    def handle(self, *args, scheduled=False, **options):
        run = run_backup(kind=BackupRun.Kind.SCHEDULED if scheduled else BackupRun.Kind.MANUAL)
        if run.state != BackupRun.State.OK:
            raise CommandError(f"Backup failed: {run.message}")
        self.stdout.write(self.style.SUCCESS(f"Backup OK: {run.folder} ({run.total_size / 1024**2:.1f} MB)"))
