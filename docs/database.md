# Database design notes

## Two database roles

| Role | Used by | Rights |
|---|---|---|
| `cstore_owner` | migrations (`scripts\windows\migrate.ps1` sets `USE_OWNER_DB=1`), tests | Owns all tables and can create the test database |
| `cstore_app` | the running web application | SELECT / INSERT / UPDATE / DELETE on tables, **except** the audit log, where it has only SELECT / INSERT |

If the web application were ever compromised, it still could not change the
table structure or rewrite the audit history.

## Audit log protection (three layers)

1. **Trigger:** `audit_no_update_delete` rejects every UPDATE or DELETE on
   `audit_auditlog`, whoever runs it.
2. **Grants:** `cstore_app` has no UPDATE, DELETE or TRUNCATE right on the table.
3. **Hash chain:** each entry stores the SHA-256 of its own content plus the
   previous entry's hash. `manage.py verify_audit_chain` recomputes the chain
   and names the first entry that was changed, removed or re-ordered. In
   production it runs every night (Phase 5).

## Time

All timestamps are stored in UTC (`timestamptz`) and shown in **Asia/Dhaka** time.

## Coming in Phase 4: stock ledger

Current stock is never typed in. It is **calculated from movements**: every
issue, return, move to maintenance and so on writes ledger entries, and the
Daily Summary is built from them. See the Phase 2 architecture document (§5).
