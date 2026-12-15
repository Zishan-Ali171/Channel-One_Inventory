# Backup and restore

## What a backup contains

Each backup is a folder `backup-YYYYMMDD-HHMMSS` inside `BACKUP_DIR`:

| File | Content |
|---|---|
| `database.dump` | The whole database (PostgreSQL custom format), including permissions and the append-only protections |
| `attachments.zip` | Every attached challan, invoice or photo |
| `MANIFEST.json` | Size and SHA-256 checksum of both files, the app version, and integrity facts (ledger rows, last audit entry) used to check a restore |

Backups are never downloadable from the website. Only the Super Admin sees the
*Backups* page.

## Setting up

In `.env`:

```
BACKUP_DIR=E:\cstore-backups          # outside the project folder; another disk or NAS is best
PG_BIN_DIR=C:\Program Files\PostgreSQL\17\bin   # only if pg_dump is not found
BACKUP_RETENTION_DAILY=14
BACKUP_RETENTION_WEEKLY=8
BACKUP_RETENTION_MONTHLY=12
```

The app refuses a `BACKUP_DIR` inside the project or the attachments folder.

## Nightly backup (Windows Task Scheduler)

Run once, as an administrator, on the server (docs/install-windows.md, step 10):

```powershell
powershell -ExecutionPolicy Bypass -File deploy\windows\install-tasks.ps1 -AppDir E:\cstore\app -Account .\svc-cstore
```

It registers the backup at 02:00 and the integrity checks at 03:00, both running as the
service account. The dashboard warns the Super Admin if the last backup failed or is
more than 26 hours old. Old backups are removed by the retention rule (newest 14
daily, 8 weekly, 12 monthly); the history rows stay.

### Where to put `BACKUP_DIR`

Not decided yet; choose at install time. Either works, the rule is only *not the disk
the database is on*:

| | Second disk in the server (e.g. `F:\cstore-backups`) | NAS share (e.g. `\\nas01\cstore-backups`) |
|---|---|---|
| Survives | the database disk failing | the whole server failing |
| Setup | grant `svc-cstore` *Modify* on the folder | a share where only `svc-cstore` (and IT admins) can write; the server reaches it by UNC path, not a mapped drive letter (tasks do not see mapped drives) |
| Watch out | a server theft or fire takes both | if the NAS is off at 02:00 the backup fails and the dashboard warns |

### Weekly off-site copy

A backup in the same building does not survive theft or fire. Once a week an IT admin
connects the external disk (say `G:`) and runs:

```powershell
cd E:\cstore\app
powershell -ExecutionPolicy Bypass -File deploy\windows\offsite-copy.ps1 -BackupDir F:\cstore-backups -Target G:\cstore-offsite
```

It copies the newest backup and checks the copy's checksums. Then the disk leaves the
building (two disks alternated is better: one is always away). Keep the disk
encrypted with BitLocker To Go: it holds staff names and the whole inventory.

Once a quarter, restore the off-site copy on a test PC (below). An untested backup is
only a hope.

## Back up now

*Admin → Backups → Back up now*. Do this before any update or large import.

## Restore (command line only)

A restore never overwrites the database in use. It creates a **new** database,
restores into it, and checks it:

```powershell
cd E:\zsn\channel-one-store
.\.venv\Scripts\python.exe manage.py restore "E:\cstore-backups\backup-20261215-020000" --into cstore_restore_1215 --confirm cstore_restore_1215 --media-to "E:\cstore\private_media_restored"
```

It refuses a backup whose checksums do not match, and it fails if the restored
database does not pass the checks: audit chain intact, stock positions equal to the
ledger, same ledger rows and last audit entry as recorded in the manifest.

To only check a backup's files: `manage.py restore <folder> --verify-only`.

### Switching to the restored database (after a real loss)

1. Stop the web service.
2. In `.env`, change the database name in `DATABASE_URL` and `DATABASE_OWNER_URL`
   to the restored one, and set `PRIVATE_MEDIA_ROOT` to the unpacked attachments.
3. Start the web service, sign in and check the dashboard and *System health*.
4. Keep the old database until you are sure; do not delete it on the same day.

### Restore drill on a second machine (UAT 12 / Phase 7.3)

1. On the test PC, install the app as in `docs/dev-setup.md` (same version).
2. Copy one backup folder to it (USB disk).
3. Run the `restore` command above, then point `.env` at the restored database.
4. Sign in and compare: Daily Summary, last documents, audit log, an attachment.
5. Record the result on the UAT sign-off form.

Development PC drill, 15 Dec 2026: backup made with *Back up now*, restored into a
new database, all checks passed. The app's runtime role could read the restored
database, and the audit log was still protected against UPDATE.
