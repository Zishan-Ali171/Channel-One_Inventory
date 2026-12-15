"""Nightly check (task 4.8): current positions and unit states must equal the ledger.

python manage.py reconcile_stock
"""

from django.core.management.base import BaseCommand, CommandError

from apps.core.health import run_reconcile


class Command(BaseCommand):
    help = "Check that stock positions and serialized units agree with the ledger."

    def handle(self, *args, **options):
        check = run_reconcile()
        if not check.ok:
            raise CommandError(f"{check.message} {check.details}")
        self.stdout.write(self.style.SUCCESS(f"OK - {check.message}"))
