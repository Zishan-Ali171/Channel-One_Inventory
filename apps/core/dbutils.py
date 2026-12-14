"""Helpers for migrations that make a table append-only.

Used for the audit log and the stock ledger: a trigger rejects UPDATE and
DELETE for everybody, and the limited application role loses those rights.
"""

import re

from django.conf import settings
from django.db import migrations

_IDENT = re.compile(r"[a-z_][a-z0-9_]{0,62}")


def _check(name):
    if not _IDENT.fullmatch(name):
        raise ValueError(f"Unsafe SQL identifier: {name!r}")
    return name


def append_only_operations(table: str):
    t = _check(table)
    trigger_sql = f"""
CREATE OR REPLACE FUNCTION {t}_block_changes() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '{t} is append-only: % is not allowed', TG_OP
        USING ERRCODE = 'insufficient_privilege';
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS {t}_no_update_delete ON {t};
CREATE TRIGGER {t}_no_update_delete BEFORE UPDATE OR DELETE ON {t}
    FOR EACH ROW EXECUTE FUNCTION {t}_block_changes();
"""
    reverse_sql = f"DROP TRIGGER IF EXISTS {t}_no_update_delete ON {t}; DROP FUNCTION IF EXISTS {t}_block_changes();"

    def revoke(apps, schema_editor):
        role = getattr(settings, "APP_DB_ROLE", "")
        if not role or not _IDENT.fullmatch(role):
            return
        with schema_editor.connection.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [role])
            if cur.fetchone():
                cur.execute(f'REVOKE UPDATE, DELETE, TRUNCATE ON {t} FROM "{role}"')

    return [
        migrations.RunSQL(trigger_sql, reverse_sql),
        migrations.RunPython(revoke, migrations.RunPython.noop),
    ]
