# Instructions for developers and AI coding assistants

Read this before changing anything. It applies to people and to AI assistants (Claude
Code reads it through `CLAUDE.md`; ChatGPT/Codex and others read `AGENTS.md`). Start
with `docs/HANDOVER.md` for the project's history and status.

## The project

Django 5.2 + PostgreSQL 17 web app replacing the Channel One Technical Store's Excel
workbooks. Windows only (development and production). Users are non-technical store
staff, so screens and messages are plain English and simple.

## Rules from the project owner (must always hold)

1. Understand the existing Excel workflow before developing (`docs/migration.md`, Phase 1 analysis).
2. Never assume missing business requirements: ask the project owner.
3. Never destroy or overwrite original source files (the Excel files are read only; the archive has a SHA-256 manifest).
4. Never expose sensitive employee or inventory information.
5. Never hardcode credentials. Secrets live only in `.env` (git-ignored); document new settings in `.env.example`.
6. Permissions are enforced on the server (`apps/accounts/permissions.py`), never only in templates or JavaScript.
7. Never silently delete historical transactions. Posted documents are corrected by a *reversal*, users are deactivated, not deleted.
8. Never allow unauthorized stock manipulation: all stock changes go through documents and the ledger.
9. Keep development and production separate (`config/settings/dev.py`, `prod.py`; separate databases).
10. Write maintainable, documented code; test every major feature before moving on.
11. Keep it simple for non-technical employees.
12. Keep the progress report current (`README.md`, `docs/HANDOVER.md`, UAT results).
13. Explain technical decisions in plain language.
14. Ask the project owner before major architectural changes and before any production deployment or change to the office server, firewall or network.
15. Audit log entries can never be edited or deleted; backups stay outside the app folder and are never downloadable or visible to Store Managers.

## Repository rules

* The GitHub repository is **public**. Never commit passwords, keys, `.env`, user lists,
  Excel files, database dumps, real staff data, or real office IP addresses/PC names.
  The pre-commit hooks (ruff, detect-secrets, Excel block) must pass; never skip them.
* Commit author for this project: as configured in the repository; small, descriptive commits on `main` (see `docs/github.md`).

## Architecture in one screen

| App | Purpose |
|---|---|
| `apps/accounts` | Users, `Role` (SUPER_ADMIN, STORE_MANAGER, MANAGEMENT), extra rights (`perm_approver`, `perm_view_costs`, `perm_import`, `perm_request_reversal`), sign-in (django-axes lockout) |
| `apps/audit` | Append-only, hash-chained audit log; use `apps.audit.services.record(...)` for every important action |
| `apps/masterdata` | Items, serial units, people, vendors, departments, locations (64 districts), categories |
| `apps/inventory` | Stock documents (OPN, GRN, ISS, RET, MOV, MNO, MNI, INC, RCV, WOF, ADJ, REV) with DRAFT → SUBMITTED → APPROVED → POSTED; append-only ledger; `StockPosition` per item/status/holder/location; Daily Summary |
| `apps/approvals` | Which document types need AGM approval; nobody approves their own document |
| `apps/reports` | `registry.py`: RPT-01…RPT-18, each with filters and Excel export (cost columns only with the cost right) |
| `apps/imports` | Excel import: upload → preview → confirm |
| `apps/legacy` | Excel archive and migration into read-only history |
| `apps/backups` | `manage.py backup` / `restore` (into a new database, with checks) |
| `apps/core` | Dashboard, middleware (session timeout, forced password change), nightly checks, system health |

The ledger and audit tables are protected by database triggers and grants: the app role
cannot UPDATE or DELETE them. Do not work around this.

## Commands (PowerShell, from the project folder)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\run-dev.ps1   # http://localhost:8000
powershell -ExecutionPolicy Bypass -File scripts\windows\test.ps1      # full test suite (must pass)
.venv\Scripts\ruff check .
.venv\Scripts\ruff format .
.venv\Scripts\python manage.py makemigrations                         # then migrate.ps1
.venv\Scripts\python manage.py verify_audit_chain
.venv\Scripts\python manage.py reconcile_stock
```

Tests and migrations use the owner role: the test settings do this automatically, and
`migrate.ps1` sets `$env:USE_OWNER_DB="1"`; other commands that create tables need it too.
Tests run in a separate throw-away database; they never touch development data.

## How to work

* Add or update tests in `tests/` with every change, including permission tests (a
  feature is done only when the database result and the permissions are verified, not
  just the page).
* Every new page needs a permission check and must not break the strict
  Content-Security-Policy (no inline scripts or styles; put JS in `static/`).
* New business rules, approvals or reports: confirm with the project owner first.
* Update the matching document in `docs/` and the status in `docs/HANDOVER.md`.
