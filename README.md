# Channel One – Technical Store & Inventory Management

A secure, web-based replacement for the Excel workbooks used by the Channel One
(ONE Entertainment Limited) Technical Store. It covers the daily stock summary,
issue and return, correspondents, out-station, maintenance, memory cards,
audit and reports.

> **Status:** Phase 4, *Core Inventory*, built and awaiting approval. Reports,
> Excel import and backups come in Phases 5–6.

## What is in Phase 4

| Area | What it does |
|---|---|
| Master data | Items (automatic codes such as `CAM-0001`), serial units, people (staff, district correspondents, external), vendors, departments, the 64 districts and categories A–I as in the Excel sheet. Managers can *propose* new items, people and vendors; the Super Admin activates them. |
| Documents | Receipt, Issue (Permanent / Temporary / Correspondent / Out Station), Return, Status change, Maintenance out/in, Missing/Damaged incident, Recovery, Write-off, Adjustment, Opening balance. Each document is created as a draft, then reviewed, then posted. |
| Ledger | Every movement is written to an append-only stock ledger that the database itself refuses to change or delete. Stock can never go below zero, and two people cannot issue the same last unit at the same time. |
| Corrections | A posted document is never edited. A *reversal* creates the exact opposite document. |
| Approvals | Write-offs and adjustments need AGM approval. Nobody can approve their own document. |
| Daily Summary | The Excel "Daily Summary" layout, calculated live from the ledger. It can show the position at any past date and time, highlights items below minimum stock, and prints. |
| Holders / Exit Clearance | Everything a person holds, with a printable clearance sheet. A person cannot be marked as left while they still hold items unless a reason is given. |
| Memory cards | One-click issue and return board. |
| Other | Overdue returns, stock counts (differences become adjustment/incident drafts), private attachments (PDF/JPG/PNG, checked by content), `manage.py reconcile_stock`. |

## What is in Phase 3

| Area | What it does |
|---|---|
| Sign-in | Individual accounts and Argon2 password hashing. The account locks after 5 failed attempts (15 min). The first sign-in forces a password change. |
| Sessions | Sign-out after 30 min idle (with a warning 2 min before) and 12 h maximum. |
| Roles | Super Administrator, Store Manager, Management/Auditor (read-only), plus extra permissions such as *Approver (AGM)*. Every page checks permissions on the server. |
| Users | The Super Admin creates and edits users, sets temporary passwords and deactivates accounts. Accounts are never deleted. The last Super Admin cannot be removed. |
| Audit log | Records every sign-in, failure, lockout, user change and refused access. The database blocks changes and deletions, and a hash chain detects tampering (`manage.py verify_audit_chain`). |
| Security headers | Strict Content-Security-Policy (no inline scripts), clickjacking protection, CSRF and HttpOnly cookies. |

## Quick start (development PC, Windows)

See **[docs/dev-setup.md](docs/dev-setup.md)** for the full guide. In short:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\setup-dev.ps1   # Python packages
powershell -ExecutionPolicy Bypass -File scripts\windows\setup-db.ps1    # database + .env
powershell -ExecutionPolicy Bypass -File scripts\windows\migrate.ps1     # create tables
.venv\Scripts\python manage.py create_superadmin                         # first admin
powershell -ExecutionPolicy Bypass -File scripts\windows\run-dev.ps1     # http://localhost:8000
powershell -ExecutionPolicy Bypass -File scripts\windows\test.ps1        # automated tests
```

## Project layout

```
config/            Django settings (base / dev / test / prod), URLs
apps/core/         dashboard, session-timeout & forced-password middleware, error pages
apps/accounts/     users, roles, permissions (permissions.py), sign-in views
apps/audit/        append-only audit log, hash chain, verify command
templates/ static/ pages, CSS, JS (no inline scripts)
scripts/windows/   setup, migrate, run and test helpers
docs/              setup, database, roles, GitHub guides
tests/             pytest suite
```

## Rules this code follows

- No passwords, keys or real data in the repository. `.env` is git-ignored and
  only `.env.example` is committed. Excel files are blocked by `.gitignore` and
  by a pre-commit hook.
- Permissions are checked on the server, never only in the browser.
- History is never deleted. Users are deactivated and audit entries are permanent.
- Development runs on `localhost` only. Production deployment needs approval (Phase 8).
