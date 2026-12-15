# Go-live: checklist, cut-over and rollback

Production deployment starts only when **the UAT sign-off form is signed and the
project owner has approved go-live in writing** (roadmap 8.5).

## Decisions still needed before go-live

| # | Decision | Owner | Recommendation |
|---|---|---|---|
| D1 | Go-live date (a quiet day, not before a big event) | AGM | A Sunday–Monday start, so the first week is a full working week |
| D2 | Backup location: second disk or NAS (docs/backup-restore.md) | IT | NAS, if one exists |
| D3 | Parallel running with Excel | AGM | **No double entry** (two records always drift apart). Excel stays read-only for reference for 30 days |
| D4 | Which documents need AGM approval (now: write-off, adjustment) | AGM | Keep these two; add more later from *Approval rules* if needed |
| D5 | Office hours and days off for the after-hours filter | AGM | 09:00–18:00; tell us the weekly off day |
| D6 | Who are the Super Admins (at least 2, named people) | Project owner | IT person + store in-charge |

## Go-live checklist

Tick each item and initial it. Everything must be ticked before users get the address.

**Server** (docs/install-windows.md)

- [ ] `check --deploy` shows no issues
- [ ] `https://<server name>` opens on a store PC with **no certificate warning**
- [ ] `http://<server name>` goes to https automatically
- [ ] The app is *not* reachable on port 8001 from another PC, and PostgreSQL is not reachable on 5432 from another PC
- [ ] `.env` can be read only by Administrators and `svc-cstore`
- [ ] The web service runs as `svc-cstore`, starts by itself after a server restart (restart the server once to prove it)
- [ ] Backup task and checks task ran once by hand; *Backups* and *System health* show OK
- [ ] One restore of that backup done on a test PC (docs/backup-restore.md)
- [ ] Caddy data folder (`E:\cstore\caddy\data`) copied to the off-site disk
- [ ] Server time zone and clock correct (the app records Dhaka time)

**Accounts**

- [ ] Two named Super Admins (D6); each signed in and changed their password
- [ ] One account per store staff member and for the AGM; no shared accounts
- [ ] AGM has *Approver* ticked; cost rights given only to those who need them
- [ ] No UAT or test accounts in production (production starts from an empty database)

**Data**

- [ ] Catalogue (items, categories, people, departments, vendors) imported and checked
- [ ] Opening balance posted from the cut-over count (below)
- [ ] Daily Summary matches the physical count, item by item, signed by the store in-charge
- [ ] Old Excel files archived read-only and loaded into *Old Excel history*

**People**

- [ ] Every user has the quick reference at their desk and has done one issue and one return in UAT
- [ ] Users know who to call in the first week (name and phone)

## Cut-over plan

| When | What | Who |
|---|---|---|
| **Day −14** | UAT signed; go-live approved in writing; D1–D6 answered | AGM, project owner |
| Day −10 | Server installed and checked (checklist *Server*); test restore done | IT |
| Day −7 | Accounts created; catalogue imported into production and checked by the store team; one last migration dry run against the newest Excel files | Super Admin, store |
| Day −2 | Tell everyone: *from Day 0 morning, equipment is issued only through the new system* | AGM |
| **Day −1, end of day** | **Excel frozen**: last entries made, files copied to the archive folder and set read-only. Nothing more is written in Excel. | Store in-charge |
| Day −1 evening | **Physical count** of everything in the store; equipment that is out is listed per holder from the Excel issue sheets and confirmed by phone where in doubt | Store team |
| Day −1 night | Opening balance built from the count (docs/migration.md), imported, reviewed, **posted**; Daily Summary printed and signed against the count sheets | Super Admin + store in-charge |
| Day −1 night | *Back up now* (the "day zero" backup; keep it permanently) | Super Admin |
| **Day 0** | Go live. All issues/returns in the system. Super Admin on hand all day | Everyone |
| Day 0 evening | Daily Summary vs shelf check of 10 random items | Store in-charge |
| Day +1 to +7 | Daily: shelf check of 10 items, overdue list, any problem written down and sent to the Super Admin | Store, Super Admin |
| **Day +3** | **Go / no-go review** with the AGM: continue, or roll back to Excel (below) | AGM |
| Day +30 | Excel reference copies no longer needed day-to-day (they stay in the archive and in *Old Excel history*) | AGM |

During the cut-over evening equipment should not move. If something must go out, write
it on paper and enter it as the first document on Day 0.

## Rollback plans

### A. A software update goes wrong

`update.ps1` stops before starting the app if anything fails, and always makes a
backup first.

1. `Stop-Service cstore-web`
2. Put the old code back: copy `E:\cstore\releases\<newest timestamp>\*` into
   `E:\cstore\app\` (the `.venv` was not touched), then run
   `.\.venv\Scripts\python.exe -m pip install -r requirements\prod.txt`.
3. If the update changed the database (step 4/6 ran), restore the backup made in step
   1/6 into a new database and point `.env` at it (docs/backup-restore.md → *Switching
   to the restored database*). Anything entered after the update is lost; that is why
   updates are done after working hours.
4. `Start-Service cstore-web`, sign in, check *System health*.

### B. Back to Excel in the first days (go-live fails)

Only on the AGM's decision (normally at the Day +3 review), for example if the store
cannot work with the system or the figures cannot be trusted.

1. *Back up now* (keeps everything entered in the system).
2. Export *Stock (Daily Summary)* and *Holdings by holder* to Excel: these are the
   current figures in the familiar layout. They become the new Excel sheets.
3. Every document posted since Day 0 is in *Documents* and the audit log, and can be
   exported, so nothing done in the system is lost.
4. Stop the web service; the store continues in Excel. Fix the cause, then repeat the
   cut-over from a new count.

### C. The server fails

Restore the newest backup on another Windows PC or server (docs/backup-restore.md;
install as in docs/install-windows.md). At most one day's entries are lost; re-enter
them from the printed slips. If the backup disk was also lost, use the off-site copy.
