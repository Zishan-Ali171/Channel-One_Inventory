# Installing on the office Windows Server

For the IT person who installs the system. Allow about half a day. Nothing here is
done by the developer: **production installation happens only after the UAT sign-off
and your written approval** (Phase 8.5).

```
 Office PCs ──HTTPS 443──▶ Caddy (certificate, static files)
                              │ 127.0.0.1:8001 (not reachable from the network)
                              ▼
                           Waitress (the app, Windows service)
                              │ localhost:5432 (not reachable from the network)
                              ▼
                           PostgreSQL 17 ──nightly──▶ backup disk / NAS ──weekly──▶ off-site disk
```

## 1. Server requirements

| | Minimum | Recommended |
|---|---|---|
| Windows | Windows Server 2019 | Windows Server 2022 or 2025, updates on |
| CPU / memory | 2 cores, 4 GB | 4 cores, 8 GB |
| Disk for the system (e.g. `E:`) | 20 GB free | 50 GB |
| Backup location | A **second disk** or a NAS share, 50 GB | 200 GB |
| Off-site | An external USB disk, rotated weekly | two disks, alternated |
| Network | Fixed IP address on the office LAN; a DNS name, e.g. `store.channelone.local` (ask IT to add it to the office DNS) | |
| Power | UPS | UPS with automatic shutdown |

Users only need a modern browser (Edge, Chrome or Firefox). Nothing is installed on
their PCs except, once, the internal certificate (step 8).

## 2. Software to download (official sources only)

| Software | Version | From |
|---|---|---|
| Python | 3.13, 64-bit | python.org → Downloads → Windows |
| PostgreSQL | 17 | postgresql.org → Download → Windows (EDB installer) |
| Caddy | 2.x, windows/amd64 | caddyserver.com → Download, or GitHub `caddyserver/caddy` releases |
| WinSW | 2.x, `WinSW-x64.exe` | GitHub `winsw/winsw` releases |
| The application | tagged release, e.g. `v1.0.0` | GitHub repository → Releases (or `git clone` and `git checkout v1.0.0`) |

If the server has no internet access, prepare the Python packages on another PC:
`pip download -r requirements\prod.txt -d wheels --platform win_amd64 --only-binary=:all: --python-version 3.13`
and copy the `wheels` folder over.

## 3. Folders and the service account

As Administrator:

```powershell
New-Item -ItemType Directory -Force E:\cstore\app, E:\cstore\private_media, E:\cstore\staticfiles, E:\cstore\logs, E:\cstore\caddy, E:\cstore\services, E:\cstore\releases
```

Create a local user **`svc-cstore`** (Computer Management → Local Users): a long
random password kept in the company password safe, *password never expires*, not a
member of Administrators. It runs the web service and the nightly tasks.

Permissions (the account needs nothing else):

```powershell
icacls E:\cstore\app /grant "svc-cstore:(OI)(CI)RX"
icacls E:\cstore\private_media /grant "svc-cstore:(OI)(CI)M"
icacls E:\cstore\logs /grant "svc-cstore:(OI)(CI)M"
icacls F:\cstore-backups /grant "svc-cstore:(OI)(CI)M"
```

(`F:\cstore-backups` = your backup folder; for a NAS share, give `svc-cstore` write
access on the share instead.) Grant it *Log on as a batch job* and *Log on as a
service* (Local Security Policy → User Rights Assignment).

## 4. PostgreSQL

Install PostgreSQL 17 with the defaults (service `postgresql-x64-17`, port 5432) and
choose a strong password for the `postgres` administrator; keep it in the password
safe. Then make sure it only listens on the server itself: in
`C:\Program Files\PostgreSQL\17\data\postgresql.conf` set
`listen_addresses = 'localhost'` and restart the PostgreSQL service.

## 5. The application

1. Copy the release into `E:\cstore\app` (it must contain `manage.py`).
2. Install Python 3.13 (*for all users*, *add to PATH* not required).
3. In `E:\cstore\app`:

   ```powershell
   py -3.13 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements\prod.txt
   ```
   (offline: add `--no-index --find-links D:\wheels`)

4. Create the database, its two roles and the production `.env`. You are asked for
   the `postgres` password once; it is not stored:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\windows\setup-db.ps1 -Production -HostName store.channelone.local -DataDir E:\cstore -BackupDir F:\cstore-backups
   ```

5. Protect `.env` (it holds the database passwords) so only Administrators and the
   service account can read it:

   ```powershell
   icacls E:\cstore\app\.env /inheritance:r /grant:r "Administrators:F" "svc-cstore:R"
   ```

## 6. Database tables, static files, first administrator

```powershell
cd E:\cstore\app
powershell -ExecutionPolicy Bypass -File scripts\windows\migrate.ps1
.\.venv\Scripts\python.exe manage.py collectstatic --noinput
.\.venv\Scripts\python.exe manage.py check --deploy --fail-level WARNING
.\.venv\Scripts\python.exe manage.py create_superadmin
```

`check --deploy` must say *no issues*. `create_superadmin` asks for the name and a
password on screen (never written to a file). Use a person's own account, not a
shared one.

## 7. Windows services

1. Copy `cstore-web.xml`, `cstore-proxy.xml` and `Caddyfile` from
   `E:\cstore\app\deploy\windows\` to **`E:\cstore\services\`**. Edit them only there:
   updates replace the app folder but never touch `services`.
2. Copy `WinSW-x64.exe` twice into `E:\cstore\services\`, renamed `cstore-web.exe` and
   `cstore-proxy.exe` (WinSW reads the `.xml` with the same name). Copy `caddy.exe`
   into `E:\cstore\caddy\`.
3. In `E:\cstore\services\Caddyfile` replace `store.channelone.local` with the
   server's real DNS name (2 places) if different, and check the folders.
4. Check the Caddyfile:
   `E:\cstore\caddy\caddy.exe validate --config E:\cstore\services\Caddyfile --adapter caddyfile`
   must end with *Valid configuration*.
5. Install and start:

   ```powershell
   cd E:\cstore\services
   .\cstore-web.exe install
   .\cstore-proxy.exe install
   ```

6. In *services.msc*, open **Channel One Store - web application** → *Log On* →
   *This account* `.\svc-cstore` and its password. (Caddy can stay on *Local System*:
   it needs to bind ports 80/443.)
7. Start both: `Start-Service cstore-web, cstore-proxy`.

Logs are in `E:\cstore\logs` (`cstore-web.*.log`, `cstore-proxy.*.log`,
`caddy-access.log`).

## 8. HTTPS certificate (internal)

Caddy creates its own small certificate authority the first time it starts and keeps it
in `E:\cstore\caddy\data\caddy\pki\authorities\local\`. Browsers trust it once its
**root certificate** is installed:

* `root.crt` from that folder → office PCs → *Trusted Root Certification Authorities*
  (best: by Group Policy; or double-click → Install → Local Machine).
* Never copy `root.key` anywhere: it stays on the server (and in the folder backup
  below). Back up `E:\cstore\caddy\data` once to the off-site disk; if it is lost,
  Caddy makes a new authority and the root must be installed on the PCs again.

Then open `https://store.channelone.local` on a PC: no certificate warning, the sign-in
page appears.

## 9. Firewall (LAN only)

```powershell
New-NetFirewallRule -DisplayName "Channel One Store HTTPS" -Direction Inbound -Protocol TCP -LocalPort 443 -RemoteAddress LocalSubnet -Action Allow
New-NetFirewallRule -DisplayName "Channel One Store HTTP->HTTPS" -Direction Inbound -Protocol TCP -LocalPort 80 -RemoteAddress LocalSubnet -Action Allow
```

Nothing else is opened: the app (8001) and PostgreSQL (5432) listen on the server only.
If other office subnets need access, replace `LocalSubnet` with them (e.g.
`192.168.10.0/24`). **Do not** forward these ports from the internet router; remote
users come in through the office VPN.

## 10. Nightly tasks and backups

```powershell
cd E:\cstore\app
powershell -ExecutionPolicy Bypass -File deploy\windows\install-tasks.ps1 -AppDir E:\cstore\app -Account .\svc-cstore
```

This registers the 02:00 backup and the 03:00 integrity checks. Run each once from
Task Scheduler, then check *Admin → Backups* and *System health*. Weekly off-site copy
and the restore drill: docs/backup-restore.md.

## 11. Final checks

Before telling users the address, go through **docs/go-live.md → Go-live checklist**.

## Updating to a new version

Copy the new release to the server (e.g. `D:\incoming\channel-one-store-v1.0.1`), then:

```powershell
cd E:\cstore\app
powershell -ExecutionPolicy Bypass -File deploy\windows\update.ps1 -NewRelease D:\incoming\channel-one-store-v1.0.1
```

It backs up first, keeps the old code in `E:\cstore\releases\`, applies database
changes, and checks the app answers. If the release notes say the service files or the
Caddyfile changed, compare them with your copies in `E:\cstore\services\` by hand. If anything fails: docs/go-live.md → Rollback.
