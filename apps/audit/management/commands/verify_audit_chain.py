from django.core.management.base import BaseCommand, CommandError

from apps.core.health import run_audit_chain_check


class Command(BaseCommand):
    help = "Re-computes the audit log hash chain and reports the first broken entry, if any."

    def handle(self, *args, **options):
        check = run_audit_chain_check()
        if not check.ok:
            raise CommandError(check.message)
        self.stdout.write(self.style.SUCCESS(f"OK - {check.message}"))
