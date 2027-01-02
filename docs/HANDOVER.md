# Project handover – Channel One Technical Store & Inventory System

Handed over 15 Dec 2026. This page summarises everything done so far, where every
piece is, how to continue on another PC, and what is still open. Read it first, then
`README.md` (feature list per phase) and `AGENTS.md` (rules for anyone, human or AI,
who changes the code).

## 1. What the system is

A web application that replaces the Excel workbooks of the Channel One (ONE
Entertainment Limited) Technical Store: Daily Summary, issue and return, correspondents
and out-station, maintenance, missing/damaged and write-offs, memory cards, purchases,
approvals, audit log, reports with Excel export, backups.

| Part | Choice |
|---|---|
| Language / framework | Python 3.13, Django 5.2 |
| Database | PostgreSQL 17 (two roles: `cstore_owner` owns tables and runs migrations/tests/backups; `cstore_app` is the limited role the web app uses) |
| Server (planned) | Windows Server: Waitress (app) behind Caddy (HTTPS, internal certificate). Office network only, never the internet. |
| Security | Individual accounts, Argon2 passwords, lockout after 5 failures, forced password change, 3 roles + extra rights checked on the server, append-only stock ledger and audit log protected by the database, hash-chained audit log, strict security headers |
| Tests | 236 automated tests (`pytest`), lint with `ruff`, secret scan with `detect-secrets` on every commit |

Users: **Super Admin** (IT/store in-charge), **Store Manager** (6 store staff),
**Management** (AGM; read-only, plus the *Approver* right for write-offs and
adjustments). Details in `docs/roles.md`.

## 2. What has been done

The project followed a master prompt with 8 phases; the project owner approved each
phase before the next one started.

| Phase | Result | Commit |
|---|---|---|
| 1 Discovery | Analysis of every Excel workbook, the workflow and the data problems | outside git (private bundle, folder 3) |
| 2 Architecture | Requirements, technical architecture, wireframes, roadmap and test plan | outside git (private bundle, folder 3) |
| 3 Foundation | Sign-in security, roles, users, append-only audit log | 5c44aaa |
| 4 Core inventory | Items, units, people, vendors, documents (draft → post), ledger, Daily Summary, holders/exit clearance, memory cards, stock counts, attachments | 261fb14 |
| 5 Approvals & audit | Approval rules, audit search, user activity, nightly integrity checks, system health | b012d61 |
| 6 Reports & Excel | 18 reports with Excel export, Excel import with preview, migration of the old Excel files into read-only history | f8c0f7f |
| 7 Backup & UAT prep | Backup/restore with checksums and checks, remaining tests, UAT script, user guide, quick reference | 4db7439 |
| 8 Deployment prep | Production settings, Windows Server install guide, services, scheduled tasks, update and rollback, go-live checklist | a9cc66f |
| UAT round 1 | Developer ran all 12 UAT scenarios on a copy loaded from the real Excel data; 5 findings fixed (`docs/uat/UAT-results-round1.md`) | 2153f7f |
| Office network | The UAT copy served to office PCs over HTTPS from one PC (interim, `docs/office-network.md`); confirmed from a second office PC | 7142706 |

Decisions already made by the project owner:

* Windows Server; Waitress behind Caddy; internal HTTPS certificate.
* Old Excel register rows are kept in a separate read-only history table, not as stock documents.
* Release 1 scope: Technical Store field equipment and satellite receivers. Office IT
  equipment and the L-17 fixed assets are Release 2.
* The repository is public, so it must never contain passwords, keys, real data or Excel files.

## 3. Where everything is

| What | Where | How the senior gets it |
|---|---|---|
| Source code, documentation, tests, deployment scripts | GitHub `Zishan-Ali171/Channel-One_Inventory` (branch `main`) | `git clone`; ask the owner to add you as a collaborator to push |
| Original Excel files (frozen copy + SHA-256 manifest) and migration outputs | Private handover bundle, folder 1 | USB disk / private share (contains staff names) |
| UAT database (real catalogue + opening balance from Excel, test documents, test accounts) | Private handover bundle, folder 2 (`backup-…` made by `manage.py backup`) | same |
| Phase 1 analysis and Phase 2 design documents | Private handover bundle, folder 3 | same |
| Passwords (`.env`, `.dev-users.txt`, `.uat-users.txt`, server settings) | Only on the original PC | **Not handed over.** The new PC generates its own (`setup-db.ps1`), and the senior creates his own Super Admin (`create_superadmin`). |

## 4. Continue on another PC

1. Install Git, Python 3.13 and PostgreSQL 17 (`docs/dev-setup.md`, step 1).
2. Clone and set up:
   ```powershell
   git clone https://github.com/Zishan-Ali171/Channel-One_Inventory.git E:\cstore-dev\channel-one-store
   cd E:\cstore-dev\channel-one-store
   powershell -ExecutionPolicy Bypass -File scripts\windows\setup-dev.ps1
   powershell -ExecutionPolicy Bypass -File scripts\windows\setup-db.ps1
   powershell -ExecutionPolicy Bypass -File scripts\windows\migrate.ps1
   .venv\Scripts\python manage.py create_superadmin
   powershell -ExecutionPolicy Bypass -File scripts\windows\test.ps1
   powershell -ExecutionPolicy Bypass -File scripts\windows\run-dev.ps1
   ```
   This gives an empty development database at `http://localhost:8000` and should end with all tests passing.
3. Optional – load the UAT copy with the real Excel data (from the bundle, folder 2):
   ```powershell
   .venv\Scripts\python manage.py restore "<bundle>\2-uat-database-backup\backup-20261215-164104" --into cstore_uat --confirm cstore_uat --media-to E:\cstore-dev\uat-media
   ```
   Then in `.env` change the database name in `DATABASE_URL` and `DATABASE_OWNER_URL`
   from `cstore_dev` to `cstore_uat`, set `PRIVATE_MEDIA_ROOT=E:\cstore-dev\uat-media`,
   run `manage.py create_superadmin` to get your own Super Admin in it, and start the
   app. Use *Users* to set new passwords for the `uat.*` test accounts if you need them.
4. Optional – old Excel history: the frozen archive (bundle, folder 1) is the input of
   `legacy_load` (`docs/migration.md`). It is already loaded in the UAT copy.

## 5. What is still open

**Store team / management (business):**

* Staff UAT on their own PCs: issue/return, Daily Summary check, AGM approval; then sign
  `docs/uat/UAT-signoff.md`. So far only access from a second PC was confirmed.
* Go-live decisions D1–D6 (`docs/go-live.md`): date, backup location (NAS or second
  disk), no parallel Excel entry (recommended), which documents need AGM approval,
  office hours and weekly off day, two named Super Admins.
* Which similar names in the people list are the same person (e.g. *Ali Asgar* / *Ali
  Azgar*); employee IDs and phone numbers.
* Open questions from Phase 2: exact approval list, whether costs are recorded, item
  code format, branding, language (English now).

**Technical:**

* Where production runs: the office Windows Server (recommended, `docs/install-windows.md`)
  or the current single PC (starts automatically at boot since 23 Dec 2026, but has no nightly backup task).
* Production install and cut-over (`docs/go-live.md`): physical count → opening balance →
  Day 0 → Day +3 go/no-go review. Needs the signed UAT and written go-live approval.
* Restore drill on a second PC (`docs/backup-restore.md`), printing check on the real printer.
* Release 2 (office IT equipment, L-17 fixed assets) not started.

## 6. Documentation map

| File | For |
|---|---|
| `docs/System-Documentation.pdf` | **The whole system in one document** (source: `system-documentation.html`; update both) |
| `README.md` | Feature list per phase, quick start |
| `AGENTS.md` | Rules and conventions for developers and AI assistants |
| `docs/dev-setup.md` | Development PC setup |
| `docs/roles.md` | Roles and rights |
| `docs/database.md` | Database roles and protections |
| `docs/migration.md` | Excel archive, migration, opening balance |
| `docs/manual/Store-Manager-Manual.pdf` | **Printable step-by-step manual for store staff** (source: `store-manager-manual.html`, demo data only) |
| `docs/user-guide.md`, `docs/quick-reference.md` | Short guide and one-page desk reference for store staff |
| `docs/uat/` | UAT script, round 1 results, sign-off form |
| `docs/install-windows.md` | Production install on Windows Server |
| `docs/office-network.md` | Interim single-PC office access |
| `docs/go-live.md` | Decisions, checklist, cut-over, rollback |
| `docs/backup-restore.md`, `docs/operations.md` | Running the system |
| `docs/github.md` | Git and GitHub workflow |
