from django.core.management.base import BaseCommand, CommandError

from apps.legacy.migrate import MigrationError, run


class Command(BaseCommand):
    help = (
        "Read the frozen Excel archive and write review workbooks into it. "
        "Dry run by default; --apply also stores the old daily sheets and register rows as read-only history."
    )

    def add_arguments(self, parser):
        parser.add_argument("archive", help="Folder made by legacy_archive (excel-archive-YYYYMMDD-HHMMSS)")
        parser.add_argument("--apply", action="store_true", help="Save the history to the database")

    def handle(self, *args, archive, apply, **options):
        try:
            out_dir, counts = run(archive, apply=apply)
        except MigrationError as exc:
            raise CommandError(str(exc)) from exc
        for k, v in counts.items():
            self.stdout.write(f"  {k.replace('_', ' ')}: {v}")
        self.stdout.write(self.style.SUCCESS(f"Review files written to {out_dir}"))
        if not apply:
            self.stdout.write("Dry run: nothing was saved. Run again with --apply when the review is done.")
