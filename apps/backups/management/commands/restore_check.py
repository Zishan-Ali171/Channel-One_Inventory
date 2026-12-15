import json

from django.core.management.base import BaseCommand
from django.db import connection

from apps.audit.services import verify_chain
from apps.backups.services import integrity_facts
from apps.core.health import POSITIONS_VS_LEDGER, UNITS_VS_POSITIONS


class Command(BaseCommand):
    help = "Read-only integrity check of the connected database; prints one JSON line (used by restore)."

    def handle(self, *args, **options):
        audit_ok, checked, bad_id, _msg = verify_chain()
        with connection.cursor() as cur:
            cur.execute(POSITIONS_VS_LEDGER)
            pos = cur.fetchall()
            cur.execute(UNITS_VS_POSITIONS)
            units = cur.fetchall()
        self.stdout.write(
            json.dumps(
                {
                    "database": connection.settings_dict["NAME"],
                    "audit_ok": audit_ok,
                    "audit_checked": checked,
                    "audit_first_bad": bad_id,
                    "reconcile_ok": not pos and not units,
                    "facts": integrity_facts(),
                }
            )
        )
