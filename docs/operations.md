# Operations: nightly checks, audit and approval rules

## Nightly integrity checks (FR-AUD-05, task 4.8)

`manage.py nightly_checks` runs two checks and stores each result:

| Check | What it proves |
|---|---|
| Audit chain check | No audit entry was changed, deleted or reordered directly in the database (hash chain). |
| Stock reconciliation | Every stock figure and every serial unit's status equals the sum of the ledger. |

Results appear on **Admin → System health**. The Super Admin's dashboard shows a red
warning if a check failed, never ran, or has not run for more than 26 hours.
A Super Admin can also press **Run now** on the health page. Every run is written to the audit log.

### Scheduling it on Windows (development PC or a Windows server)

Run this once in an **administrator** PowerShell window. It creates a task that runs every night at 02:00:

```powershell
schtasks /Create /TN "ChannelOne Store nightly checks" /SC DAILY /ST 02:00 /RU SYSTEM /TR "powershell -NoProfile -ExecutionPolicy Bypass -File E:\zsn\channel-one-store\scripts\windows\nightly-checks.ps1"
```

Change the path if the project lives elsewhere. To run it straight away: `schtasks /Run /TN "ChannelOne Store nightly checks"`.
To remove it: `schtasks /Delete /TN "ChannelOne Store nightly checks" /F`.

On the production server do not use this command: `deploy\windows\install-tasks.ps1` registers the checks
(03:00) and the backup (02:00) to run as the service account instead of SYSTEM (docs/install-windows.md, step 10).

### If a check fails

- **Audit chain check failed:** someone changed the database directly, outside the application.
  Do not "fix" the row. Note the entry number shown, keep a copy of the database,
  and investigate who had database access at that time. The application itself cannot change audit entries.
- **Stock reconciliation failed:** stored stock figures disagree with the ledger. The ledger is the truth.
  Report it; do not post adjustments to hide it until the cause is known.

## Audit log (FR-AUD-04)

- **Audit log**: search by user, module, action, record (document number, serial, name or ID),
  IP address, date range, outcome (failed/refused only), and **after hours**.
- **After hours** means before `OFFICE_HOURS_START` or from `OFFICE_HOURS_END` (default 09:00–18:00, Dhaka time),
  plus any `OFFICE_DAYS_OFF` (e.g. `FRI,SAT`). Both times can also be changed in the filter itself.
  It only *highlights* activity. Nobody is blocked from working late (decision 3: no shift-based restriction).
- Store Managers see only their own entries. Super Admin and Management see everything.
- **Export to Excel** keeps the current filter. Every export is itself recorded in the audit log.
  Exported cells are written as plain text, so a name such as `=HYPERLINK(...)` can never run as a formula.
- **User activity** (Super Admin and Management) shows, per user and period: actions, sign-ins,
  failed sign-ins, refused access, documents posted and after-hours actions.

## Approval rules (BR-13)

**Admin → Approval rules** (Super Admin only) decides which document types need an Approver (AGM)
before they change stock. It starts with **Write-off** and **Adjustment** on.

- Every change needs a reason and is audited (before/after).
- Turning a rule off does not post documents that are already waiting. An approver still decides those.
- Nobody can approve a document they created, including the Super Admin.
- Approvers see a red number next to **Approvals** in the menu: documents waiting for *their* decision.

## Security headers (task 5.4)

Every response carries a strict Content-Security-Policy (no inline scripts, no plugins, no framing),
`X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`,
`Cross-Origin-Opener-Policy: same-origin` and a `Permissions-Policy` that switches off camera,
microphone, location, payment and USB. Pages shown to a signed-in user are sent with
`Cache-Control: no-store`, so shared store PCs do not keep copies of staff or stock data.
Production adds HTTPS-only cookies and HSTS (`config/settings/prod.py`).

The test `tests/test_permission_matrix.py` opens **every page as every role** (anonymous, Super Admin,
Store Manager, Management, Management with Approver) and checks the expected result.
A new page that is not added to that table makes the test fail.
