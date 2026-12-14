"""Make the audit log append-only at the database level.

1. A trigger rejects every UPDATE and DELETE on audit_auditlog, whoever runs it.
2. The limited application role loses UPDATE/DELETE/TRUNCATE rights on it.
"""

import re

from django.conf import settings
from django.db import migrations

TRIGGER_SQL = """
CREATE OR REPLACE FUNCTION audit_block_changes() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit_auditlog is append-only: % is not allowed', TG_OP
        USING ERRCODE = 'insufficient_privilege';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS audit_no_update_delete ON audit_auditlog;
CREATE TRIGGER audit_no_update_delete
    BEFORE UPDATE OR DELETE ON audit_auditlog
    FOR EACH ROW EXECUTE FUNCTION audit_block_changes();
"""

REVERSE_SQL = """
DROP TRIGGER IF EXISTS audit_no_update_delete ON audit_auditlog;
DROP FUNCTION IF EXISTS audit_block_changes();
"""


def revoke_from_app_role(apps, schema_editor):
    role = getattr(settings, "APP_DB_ROLE", "")
    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", role or ""):
        return
    with schema_editor.connection.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [role])
        if cur.fetchone():
            cur.execute(f'REVOKE UPDATE, DELETE, TRUNCATE ON audit_auditlog FROM "{role}"')


class Migration(migrations.Migration):
    dependencies = [("audit", "0001_initial")]

    operations = [
        migrations.RunSQL(TRIGGER_SQL, REVERSE_SQL),
        migrations.RunPython(revoke_from_app_role, migrations.RunPython.noop),
    ]
