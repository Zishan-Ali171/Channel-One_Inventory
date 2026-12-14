"""Nightly check (task 4.8): current positions and unit states must equal the ledger.

python manage.py reconcile_stock
"""

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from apps.audit.services import record

POSITIONS_VS_LEDGER = """
WITH ledger AS (
    SELECT item_id, store_id, status, holder_id, location_id, SUM(qty_delta) AS qty
    FROM inventory_ledgerentry GROUP BY 1, 2, 3, 4, 5
)
SELECT COALESCE(p.item_id, l.item_id), COALESCE(p.status, l.status),
       COALESCE(p.holder_id, l.holder_id), COALESCE(p.qty, 0), COALESCE(l.qty, 0)
FROM inventory_stockposition p
FULL OUTER JOIN ledger l
  ON p.item_id = l.item_id AND p.store_id = l.store_id AND p.status = l.status
 AND p.holder_id IS NOT DISTINCT FROM l.holder_id AND p.location_id IS NOT DISTINCT FROM l.location_id
WHERE COALESCE(p.qty, 0) <> COALESCE(l.qty, 0)
"""

UNITS_VS_POSITIONS = """
WITH u AS (
    SELECT item_id, status, holder_id, location_id, COUNT(*) AS n
    FROM masterdata_assetunit WHERE status IS NOT NULL GROUP BY 1, 2, 3, 4
), p AS (
    SELECT p.item_id, p.status, p.holder_id, p.location_id, SUM(p.qty) AS n
    FROM inventory_stockposition p JOIN masterdata_item i ON i.id = p.item_id
    WHERE i.tracking = 'SERIAL' AND p.qty <> 0 GROUP BY 1, 2, 3, 4
)
SELECT COALESCE(u.item_id, p.item_id), COALESCE(u.status, p.status), COALESCE(u.n, 0), COALESCE(p.n, 0)
FROM u FULL OUTER JOIN p
  ON u.item_id = p.item_id AND u.status = p.status
 AND u.holder_id IS NOT DISTINCT FROM p.holder_id AND u.location_id IS NOT DISTINCT FROM p.location_id
WHERE COALESCE(u.n, 0) <> COALESCE(p.n, 0)
"""


class Command(BaseCommand):
    help = "Check that stock positions and serialized units agree with the ledger."

    def handle(self, *args, **options):
        with connection.cursor() as cur:
            cur.execute(POSITIONS_VS_LEDGER)
            pos_diffs = cur.fetchall()
            cur.execute(UNITS_VS_POSITIONS)
            unit_diffs = cur.fetchall()
        ok = not pos_diffs and not unit_diffs
        details = {
            "position_differences": [
                {"item": r[0], "status": r[1], "holder": r[2], "position": r[3], "ledger": r[4]} for r in pos_diffs[:50]
            ],
            "unit_differences": [
                {"item": r[0], "status": r[1], "units": r[2], "position": r[3]} for r in unit_diffs[:50]
            ],
        }
        record(action="STOCK_RECONCILE", module="inventory", username="system", after=details, success=ok)
        if not ok:
            raise CommandError(
                f"{len(pos_diffs)} position difference(s) and {len(unit_diffs)} unit difference(s) found: {details}"
            )
        self.stdout.write(self.style.SUCCESS("OK – stock positions and units match the ledger."))
