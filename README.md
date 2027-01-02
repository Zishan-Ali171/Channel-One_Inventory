# Channel One – Technical Store & Inventory Management

A secure, web-based replacement for the Excel workbooks used by the Channel One
(ONE Entertainment Limited) Technical Store. It covers the daily stock summary,
issue and return, correspondents, out-station, maintenance, memory cards,
audit and reports.

> **Status:** All 8 phases approved. UAT round 1 done on the real Excel data (all 12 scenarios pass
> after fixes, [results](docs/uat/UAT-results-round1.md)). The UAT copy is reachable on the office
> network over HTTPS from one office PC ([how](docs/office-network.md)); real use starts after the store
> team's UAT, sign-off and the cut-over in [docs/go-live.md](docs/go-live.md).
>
> **Store staff:** the printable manual is [docs/manual/Store-Manager-Manual.pdf](docs/manual/Store-Manager-Manual.pdf).
>
> **The whole system in one document:** [docs/System-Documentation.pdf](docs/System-Documentation.pdf).
>
> **Taking over this project?** Start with [docs/HANDOVER.md](docs/HANDOVER.md) and [AGENTS.md](AGENTS.md).

## What is in Phase 8

| Area | What it does |
|---|---|
| Server | Windows Server: Waitress (the app, a Windows service under its own account) behind Caddy (HTTPS with an internal certificate, static files). The app and PostgreSQL listen on the server only; the firewall opens 80/443 to the office LAN only. |
| Files | `deploy/windows/`: Caddyfile, WinSW service files, `install-tasks.ps1` (02:00 backup, 03:00 checks), `update.ps1` (backup → keep old code → migrate → check → start), `offsite-copy.ps1` (weekly, checksum-verified). `setup-db.ps1 -Production` creates the production database and `.env`. |
| Checks | Production refuses a weak `SECRET_KEY` or `ALLOWED_HOSTS=*`; `check --deploy` is clean; the audit log records the real PC address behind the proxy (tested through Waitress). |
| Guides | [Install on Windows Server](docs/install-windows.md) and [go-live checklist, cut-over and rollback](docs/go-live.md). |

## What is in Phase 7

| Area | What it does |
|---|---|
| Backups | `manage.py backup` (nightly) and *Admin → Backups → Back up now*: database + attachments with SHA-256 manifest, written outside the project, retention 14 daily / 8 weekly / 12 monthly, dashboard alert if failed or older than 26 h. Never downloadable. |
| Restore | `manage.py restore <backup> --into <new db>` (command line only): checks the checksums, restores into a **new** database, then verifies the audit chain, stock vs ledger and the manifest figures. Drill passed on the development PC. |
| Tests | Test-plan gaps closed (lockout cool-off, partial and multi-target returns, In Hand ⇄ Stock, recovery, ± adjustments, randomized movements vs totals, reject reason, Dhaka midnight, every audited event, migration workbook → import → balances, backup/restore). |
| UAT | Script for the 6 store staff and the AGM ([docs/uat/UAT-script.md](docs/uat/UAT-script.md)) and sign-off form ([docs/uat/UAT-signoff.md](docs/uat/UAT-signoff.md)). |
| Guides | [User guide with screenshots](docs/user-guide.md) and a one-page [store desk quick reference](docs/quick-reference.md). |

## What is in Phase 6

| Area | What it does |
|---|---|
| Reports | 18 reports (*Reports* menu): Daily Summary at any date and time, stock by status, receive register, issues, returns, item ledger, low stock, holdings by holder, overdue, maintenance, missing & damaged with sign-off, adjustments, memory cards, department usage, warranty. Each has filters and **Export to Excel** (audited). Cost columns appear only for users allowed to see costs, on screen and in Excel. |
| Import from Excel | Templates for items, people, vendors, unit details and opening balances. Upload → preview with every problem marked → confirm (all rows, or valid rows only). Nothing is saved before confirming, and rows are checked again at confirm. Opening balances become **draft** documents that are posted like any other. |
| Excel migration | `legacy_archive` freezes the Excel folder (read-only copy + SHA-256 manifest). `legacy_load` reads it, writes an exceptions report, a catalogue and an opening-balance workbook for review (dry run), and with `--apply` keeps the old registers and daily sheets as searchable, read-only history (*Reports → Old Excel history*). Originals are never changed. |

See **[docs/migration.md](docs/migration.md)** for the step-by-step migration.

## What is in Phase 5

| Area | What it does |
|---|---|
| Approval rules | The Super Admin chooses which document types need AGM approval (Write-off and Adjustment to start). Changes need a reason and are audited. Approvers see a count of documents waiting for them in the menu. |
| Audit search | Search by user, module, action, record, IP, dates, failed/refused, and **after hours**. Entry detail with before/after values and the hash. Export to Excel (every export is audited). |
| User activity | Per user: actions, sign-ins, failed sign-ins, refused access, documents posted and after-hours activity, for any period. Excel export. |
| Nightly checks | `manage.py nightly_checks` verifies the audit hash chain and reconciles stock with the ledger. The Super Admin's dashboard warns on failure or if a check is overdue. |
| System health | Super Admin page: check results with **Run now**, database, pending updates, disk space, version. It never shows passwords or keys. |
| Security | Extra headers (Permissions-Policy, no-store caching for signed-in pages, stricter CSP, HttpOnly CSRF cookie), Excel formula-injection protection, and a test that opens every page as every role. |

See **[docs/operations.md](docs/operations.md)** for scheduling the nightly checks.

## What is in Phase 4

| Area | What it does |
|---|---|
| Master data | Items (automatic codes such as `CAM-0001`), serial units, people (staff, district correspondents, external), vendors, departments, the 64 districts and categories A–I as in the Excel sheet (Super Admin and Store Managers can add more). Managers can *propose* new items, people and vendors; the Super Admin activates them. |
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
