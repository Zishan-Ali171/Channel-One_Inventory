# Office-network access from a single PC (interim setup)

Until the dedicated server (docs/install-windows.md) is ready, the system can run on
one office PC and be opened by the store staff from their own PCs over HTTPS. Set up
on 15 Dec 2026 at the project owner's request, serving the **UAT copy** (`cstore_uat`).

The real address, PC name and certificate thumbprint are **not** kept in this public
repository: they are in `E:\zsn\cstore-server\SETUP.md` on that PC. The files in
`deploy/windows/single-pc/` use the example address `192.168.10.50` and subnet
`192.168.10.0/24`.

| Part | What |
|---|---|
| App | Waitress, production settings, on 127.0.0.1:8001 only |
| HTTPS | Caddy 2.x (official release, checksum checked) with its own internal certificate for the PC's IP address |
| Firewall | One rule: TCP 80/443 to caddy.exe, only from the office subnet (`open-firewall.ps1`, run once as administrator; it also removes the *Block* rules Windows adds for caddy.exe on a *Public* network). The app port and PostgreSQL stay closed. |
| Server folder | `E:\zsn\cstore-server\` outside the project: Caddy, `server.env` (secret key and database passwords; readable only by the PC's user, Administrators and SYSTEM), logs, collected static files |

## Setting it up again

1. Copy `deploy/windows/single-pc/*` to `E:\zsn\cstore-server\`; put the official
   `caddy.exe` in `caddy\`. Replace the example address and subnet with the PC's.
2. Create `server.env` from `server.env.example` (new `SECRET_KEY`; database roles as
   in the project `.env`; database name of the copy to serve).
3. Run `open-firewall.ps1` and `install-autostart.ps1` once as administrator.
4. `start-store.ps1`; export `caddy\data\caddy\pki\authorities\local\root.crt` for the
   staff PCs with `staff-pc-certificate.txt` (fill in its thumbprint).

## Start / stop

```powershell
powershell -ExecutionPolicy Bypass -File E:\zsn\cstore-server\start-store.ps1
```

```powershell
powershell -ExecutionPolicy Bypass -File E:\zsn\cstore-server\stop-store.ps1
```

Start runs `collectstatic` and Django's deploy checks first and refuses to start if
they fail. Logs are in `E:\zsn\cstore-server\logs\`.

**Automatic start (added 23 Dec 2026):** `install-autostart.ps1`, run once as
administrator, registers the scheduled task *Channel One Store - start*. It runs
`start-store.ps1` as SYSTEM 90 seconds after every boot (retries 3 times, 5 minutes
apart), so the system comes back after a restart without anyone signing in. To start
it by hand, start that task (as administrator) rather than running `start-store.ps1`
from an app: a process started from another program (for example an AI assistant's
shell) stops when that program closes.

**Limits:** it runs only while that PC is on; if the PC's IP address changes, the
Caddyfile, `server.env` and the staff certificate notes must change too. There is no
nightly backup task on this single-PC setup yet.

## Staff PCs

Each PC trusts the certificate once (`staff-pc-certificate.txt`: per user without admin
rights, per PC, or all PCs by Group Policy). Until then browsers warn: do **not** teach
staff to click through the warning. Keep a copy of `E:\zsn\cstore-server\caddy\data`
with the backups (it holds the certificate authority's private key).

## Moving to the real database

After the cut-over (docs/go-live.md) into e.g. `cstore_prod`: change the database name
in both `DATABASE_URL` lines of `server.env`, point `PRIVATE_MEDIA_ROOT` and
`BACKUP_DIR` at the production folders, then stop and start.