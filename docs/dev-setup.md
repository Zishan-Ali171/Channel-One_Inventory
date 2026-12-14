# Development setup (Windows)

Everything runs on this PC only (`http://localhost:8000`). Nothing is installed
on the office server during development.

## 1. Prerequisites (one time)

| Tool | Version | Install |
|---|---|---|
| Git | 2.4x+ | `winget install --id Git.Git -e` |
| Python | 3.13 | `winget install --id Python.Python.3.13 -e` |
| PostgreSQL | 17 | `winget install --id PostgreSQL.PostgreSQL.17 -e --interactive` |

During the PostgreSQL wizard:
- **You** choose the `postgres` administrator password. Store it in your
  password manager. It is not saved anywhere in this project.
- Keep port **5432** and the default locale.
- Untick *Stack Builder* at the end. It is not needed.

Open a **new** PowerShell window afterwards so that `git` and `python` are on PATH.

## 2. Python environment

```powershell
cd E:\zsn\channel-one-store
powershell -ExecutionPolicy Bypass -File scripts\windows\setup-dev.ps1
```

This creates `.venv`, installs `requirements\dev.txt` and enables the
pre-commit checks (lint, secret scan, block Excel files).

## 3. Database

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\setup-db.ps1
```

The script asks once for the `postgres` password and then:
- creates role **cstore_owner**, which owns the tables and runs migrations and tests,
- creates role **cstore_app**, the limited role the web app uses,
- creates database **cstore_dev**,
- generates random passwords for both roles and a Django `SECRET_KEY`, and
  writes them to **`.env`**. That file is git-ignored, so never commit or email it.

Then create the tables and the first administrator:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\migrate.ps1
.venv\Scripts\python manage.py create_superadmin
```

## 4. Run and test

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\run-dev.ps1   # http://localhost:8000
powershell -ExecutionPolicy Bypass -File scripts\windows\test.ps1      # full test suite
.venv\Scripts\python manage.py verify_audit_chain                      # audit integrity check
```

Tests use a separate throw-away database (`test_cstore`). Your development
data is never touched.

## 5. Setting up on another computer

1. Install the prerequisites (step 1).
2. `git clone <your private GitHub URL> channel-one-store`
3. Run steps 2–4. A new `.env` with new passwords is generated, because secrets
   never travel with the code.

## Troubleshooting

| Problem | Fix |
|---|---|
| `psql.exe not found` | Run `setup-db.ps1 -PgBin "C:\Program Files\PostgreSQL\17\bin"` with the correct folder. |
| `password authentication failed for user "postgres"` | Wrong administrator password. Run the script again. |
| `.env already exists` | The database is already set up. Delete `.env` only if you want to reset the role passwords. |
| `connection refused` | Start the service: `Start-Service postgresql-x64-17` |
| Locked out while testing | Wait 15 minutes, or run `.venv\Scripts\python manage.py axes_reset_username <username>` (as owner: set `$env:USE_OWNER_DB=1` first). |
