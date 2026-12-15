from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.audit.services import record
from apps.legacy.archive import create_archive, verify_archive


class Command(BaseCommand):
    help = "Copy the Excel folder into a read-only archive with a SHA-256 manifest (originals are never changed)."

    def add_arguments(self, parser):
        parser.add_argument("source", help="Folder with the original Excel workbooks (read only)")
        parser.add_argument("archive_root", help="Folder in which the dated archive folder is created")
        parser.add_argument("--verify", action="store_true", help="Instead: verify an existing archive folder")

    def handle(self, source, archive_root, verify=False, **options):
        if verify:
            problems = verify_archive(Path(source))
            if problems:
                raise CommandError("Archive does not match its manifest: " + "; ".join(problems))
            self.stdout.write(self.style.SUCCESS("Archive matches its manifest."))
            return
        try:
            target = create_archive(Path(source), Path(archive_root))
        except (ValueError, OSError) as exc:
            raise CommandError(str(exc)) from exc
        count = len(list(target.rglob("*.xlsx")))
        record(
            action="LEGACY_ARCHIVE", module="legacy", username="system", after={"archive": str(target), "files": count}
        )
        self.stdout.write(self.style.SUCCESS(f"{count} workbooks archived to {target}"))
