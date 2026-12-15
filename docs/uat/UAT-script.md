# User Acceptance Test (UAT) – Channel One Technical Store

**Who:** the 6 store staff (Store Managers) and the AGM (Management with approver
rights), with the Super Admin. **Where:** the UAT copy of the system, never the live
one. **How long:** about half a day.

Write **Pass**, **Fail** or **Comment** for every step. A step fails if the screen is
wrong *or* if the result in the Daily Summary, the holder's page or the audit log is
wrong: check those too, not just the message on screen.

## Before you start (Super Admin)

| # | Preparation | Done |
|---|---|---|
| P1 | UAT database prepared: catalogue and opening balance imported and posted (docs/migration.md), people and departments added | ☐ |
| P2 | One account per tester; each tester signs in and sets their own password | ☐ |
| P3 | AGM account has *Approver (AGM)* ticked | ☐ |
| P4 | Approval rules: Write-off and Adjustment need approval | ☐ |
| P5 | `BACKUP_DIR` set; *Back up now* works | ☐ |
| P6 | A printer is available for slips | ☐ |

## Scenarios

### 1. Morning check *(Store Manager)*

| Step | Expected | Result |
|---|---|---|
| Sign in; open the Dashboard | Totals, overdue count and recent documents appear | |
| Open *Stock (Daily Summary)* | Same layout as the Excel sheet; In Hand cannot be typed | |
| Pick 3 items and count them on the shelf | Shelf count = In Hand + Stock | |

### 2. Temporary issue of a memory card and a battery, returned the same night

| Step | Expected | Result |
|---|---|---|
| *Memory Cards*: issue a card to a reporter with one click | Card shows the reporter and the time | |
| *Documents → + Issue*, kind *Temporary*, expected return tonight 23:00, add a battery | Draft created; nothing changes in stock yet | |
| *Review & post* → *Post now* | Number ISS-…; battery In Hand −1, Issue +1 | |
| *Memory Cards*: return the card | Card back to Ready to issue | |
| *Documents → + Return*, same reporter, tick the battery, *Add ticked items*, post | Battery back In Hand; holder's page shows nothing outstanding | |
| *Reports → Daily Memory Card report* | Card issued and returned today | |

### 3. Out Station to Cox's Bazar, one mic comes back faulty

| Step | Expected | Result |
|---|---|---|
| *+ Issue*, kind *Out Station*, destination Cox's Bazar, expected return in 3 days; add camera, tripod, 2 mics, batteries | Out Station column shows them with location Cox's Bazar | |
| *+ Return*: tick everything; set one mic to *In Maintenance* | Mic appears under MNT/Servicing; rest In Hand | |
| *+ Maintenance in* for the mic when it comes back | Mic back In Hand; *Maintenance report* shows sent/returned dates | |

### 4. Full kit to a new district correspondent

| Step | Expected | Result |
|---|---|---|
| *Holders / Exit*: add the correspondent with district | Saved; appears in the list | |
| *+ Issue*, kind *District correspondent*; add the kit; post | Correspondent column updated | |
| *Print slip* and sign | Slip lists every item and serial, with signature lines | |

### 5. New delivery: 10 batteries with serials, plus the invoice

| Step | Expected | Result |
|---|---|---|
| *+ Receipt*, vendor, challan/invoice no.; add the battery item and scan 10 serials | 10 lines, each with its serial | |
| Attach the invoice PDF; post | Number GRN-…; In Hand +10; attachment opens | |
| Scan one of the serials again into a new receipt | Refused: serial already exists | |

### 6. Lost windshield, write-off approved by the AGM

| Step | Expected | Result |
|---|---|---|
| *+ Incident (missing / damaged)*: windshield missing, place, reporter; post | Missing +1 | |
| *+ Write-off* from Missing; *Submit for approval* | Status Submitted; cannot be posted directly | |
| AGM signs in; *Approvals* shows the badge; open it; try *Reject* without a reason | Refused: a reason is required | |
| AGM approves | Posted; Missing −1; *Missing & damaged* report shows it with sign-off block | |
| The Store Manager tries to approve their own write-off | Not allowed | |

### 7. A staff member resigns

| Step | Expected | Result |
|---|---|---|
| *Holders / Exit* → the person → *Exit clearance*; print | Everything they hold, with serials | |
| Super Admin: try *Mark as left* while they still hold items | Refused | |
| *+ Return* everything; then the Super Admin marks them *left* | Accepted; they can no longer receive issues | |

### 8. Correct a mistaken issue

| Step | Expected | Result |
|---|---|---|
| Issue a tripod to the wrong person; post | Posted | |
| Open it; *Correct a mistake* with a reason (Super Admin, or a manager with the reversal right) | A reversal draft is created; *Review & post* it; stock back as before | |
| Issue it to the right person | Correct holder | |
| *Audit log*: search the document number | Shows issue, reversal and new issue, with who and when | |

### 9. Daily Summary for a past moment

| Step | Expected | Result |
|---|---|---|
| *Stock (Daily Summary)*, *As of* last Tuesday 23:00 | Shows stock as it was then | |
| Compare with the old Excel sheet of that day (*Reports → Old daily sheets*) | Same figures, or the differences are explained | |

### 10. Wrong password lockout

| Step | Expected | Result |
|---|---|---|
| Enter a wrong password 5 times | Account locked for 15 minutes | |
| Super Admin: *Users* → the user → set a temporary password | The lock is lifted; the user signs in and must change the password | |
| *User activity* report | Shows the failed sign-ins | |

### 11. Reports

| Step | Expected | Result |
|---|---|---|
| Export three reports to Excel (e.g. Stock issued, Holdings by holder, Overdue) | Files open in Excel; figures match the screen; filters listed at the top | |
| Print one report to PDF | Readable, with date and page header | |
| As a Store Manager without cost rights, open *Stock received* | No cost columns on screen or in Excel | |

### 12. Backup and restore *(Super Admin)*

| Step | Expected | Result |
|---|---|---|
| *Backups → Back up now* | OK, with size | |
| As a Store Manager, open /backups/ | Access denied | |
| Restore that backup on the test PC (docs/backup-restore.md) | Restore OK; app opens on the restored copy with the same figures | |

## Recording problems

For each failure write: scenario and step, what you did, what you expected, what
happened, a screenshot if possible. Hand the list to the Super Admin; fixes are made
in a fix round and the failed steps are tested again.
