"""Everything the nightly scheduled task runs (FR-AUD-05, task 4.8).

python manage.py nightly_checks

Exits with an error code if any check fails, so Task Scheduler / cron shows it.
Results are stored and shown to the Super Admin on the dashboard and System health page.
"""

from django.core.management.base import BaseCommand, CommandError

from apps.core.health import run_audit_chain_check, run_reconcile


class Command(BaseCommand):
    help = "Run the audit-chain check and the stock reconciliation, and store the results."

    def handle(self, *args, **options):
        failed = []
        for run in (run_audit_chain_check, run_reconcile):
            check = run()
            line = f"{check.get_kind_display()}: {'OK' if check.ok else 'FAILED'} - {check.message}"
            if check.ok:
                self.stdout.write(self.style.SUCCESS(line))
            else:
                self.stderr.write(self.style.ERROR(line))
                failed.append(check.get_kind_display())
        if failed:
            raise CommandError("Failed: " + ", ".join(failed))
