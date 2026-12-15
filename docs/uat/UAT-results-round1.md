# UAT round 1 – results (15 Dec 2026)

Run by the developer on the UAT copy, on the instruction of the project owner. This
round checks the system against the real Excel data and all 12 scenarios of
[UAT-script.md](UAT-script.md). **It does not replace the store team's own UAT:** the
people who will use the system still need to try it (see *Still for the store team*).

## Test environment

| | |
|---|---|
| Where | Development PC, separate database `cstore_uat` (the development database untouched), served on `http://127.0.0.1:8100` |
| Version | 0.8.0-dev + the fixes below |
| Accounts | `uat.admin` (Super Admin), `uat.agm` (Management + Approver + costs), `uat.store1` (Store Manager + import + reversal rights), `uat.store2`–`uat.store6` (Store Managers). Passwords in the git-ignored `.uat-users.txt`. |
| How | Scenarios 1–2 by hand in the browser; 3–12 by a script that signs in as each tester and uses the same pages and forms (every permission check applies); fixes re-checked in the browser. |

### Data loaded (from the Excel archive, through the normal import screens' code)

* **Catalogue:** 69 items from the Daily Summary of 09-12-2026, item codes generated (CAM-0001…).
* **Departments:** 11, from the issue registers (BO&E, NCA, Sports Desk, Digital Media, GFX, IT, International, Assignment Desk, HR, Archive, Sales & Marketing). Spelling variants merged (BOE → BO&E, Digital/DIGITAL → Digital Media); "Ticken" (2 rows) left out as unclear.
* **People:** 40 recipients with 4 or more rows in the issue registers, names as written. Possible duplicates (e.g. *Ali Asgar* / *Ali Azgar*, *Nahidul Haque* / *Md. Nahidul Haque*) were **kept apart**: the store team must say which are the same person.
* **Opening balance:** 336 lines, 5 documents, posted. Result: **68 of 69 items equal the Excel Total Qty**. The one difference is *Multiplug*: the Excel row has no Total Qty although 1 is shown out at Cox's Bazar (an Excel data error the system makes visible).
* **Old history:** 2,226 register rows and 530 daily sheets loaded read-only.

**UAT-only substitutions (not for production):**

* Items held by staff, correspondents or out-station teams were put on three placeholder holders ("Opening – … not yet split (UAT)") because the Excel totals do not say who holds them. At cut-over these come from the physical count and the issue registers.
* Serialized items need one serial per unit. Real serials from *Daily Equipment Details* were used where the sheet clearly matches an item (BP-U35, BP-U70, LB-SU90, Rode Wireless Pro, Starlink, Handycam, Osmo Pocket 3); the rest got placeholder serials `UATPH-<code>-nnn`. Memory cards were numbered Card 1…69.
* Out Station locations that are not districts ("17th Floor", "Seol & Bellal") were put on Dhaka.

## Results

| # | Scenario | Result | Notes |
|---|---|---|---|
| 1 | Morning check | **Pass** | Dashboard totals; Daily Summary in the Excel layout, In Hand calculated. Finding F1. |
| 2 | Temporary issue of card + battery, returned the same night | **Pass** | One-click card issue; return screen listed both items; holder clear afterwards; card report correct. |
| 3 | Out Station to Cox's Bazar, one mic back faulty | **Pass after fix** | Out Station column and location correct; faulty mic to MNT/Servicing; In Hand figures back to the start. Findings F2, F3. |
| 4 | Correspondent kit + slip | **Pass** | A Store Manager's new person is a proposal until the Super Admin activates it; slip shows serials and signature lines. |
| 5 | 10 batteries with serials + invoice PDF | **Pass** | 10 serial lines, PDF attached and opens, duplicate serial refused (BR-07). |
| 6 | Lost item → write-off → AGM | **Pass** | Cannot be posted directly; Store Manager cannot approve; rejection without reason refused; AGM approval posts it; nobody approves their own document (Super Admin tried). |
| 7 | Resignation | **Pass** | Exit clearance lists holdings; *Mark as left* refused while items are held, accepted after the return; a person who left cannot receive items. *Mark as left* is a Super Admin action (script corrected, F5). |
| 8 | Correction by reversal | **Pass** | Store Manager without the reversal right gets 403; the reversal is created as a draft to review and post; stock back; audit search by document number shows both. (Script wording corrected, F5.) |
| 9 | Daily Summary for a past moment vs Excel | **Pass** | *As of* the opening shows the Excel figures; old daily sheets searchable. |
| 10 | Lockout, then password reset | **Pass after fix** | Locked after 5 wrong passwords. Finding F4. |
| 11 | Reports and exports | **Pass** | Three reports exported to Excel; no cost columns for a Store Manager without the cost right (screen and Excel); every export audited. |
| 12 | Backup and restore | **Pass** | *Back up now* 0.5 MB; Store Manager cannot open Backups; restored into a new database: checksums, audit chain (286 entries), stock vs ledger and manifest figures all OK; both invoice PDFs restored. Restore copy then removed. |

53 scripted steps + the browser checks. Integrity after the round: audit chain intact, stock reconciliation OK.

## Findings and fixes

| No. | Finding | Severity | Fix |
|---|---|---|---|
| F1 | The Daily Summary *Remarks* column showed the import note ("From Summary-2026/12 … row 6") on every item | Minor | The migration no longer writes a note into item remarks (the import batch already records the source file); UAT items cleaned. |
| F2 | The Maintenance report listed only *Maintenance out* documents: a mic that came back faulty on a **Return** (the usual way) never appeared | Major | The report now includes everything that went into maintenance (Maintenance out, Return, Status change, opening balance); the problem text says "Came back faulty from <holder>". |
| F3 | For items counted by quantity, the Maintenance report never showed when they came back | Minor | Returns from maintenance are matched first in, first out per item; *Still away* / *Returned* filters work for them too. |
| F4 | After the Super Admin set a temporary password for a **locked-out** user, the user was still locked for 15 minutes | Major | Setting a temporary password now also lifts the lock; the audit entry records it and the message says so. |
| F5 | UAT script and user guide said a Store Manager marks a person *Left* and that a reversal is posted immediately | Doc | Corrected: *Mark as left* is a Super Admin action; a reversal is created as a draft to review and post (or submit). |

All fixes have automated tests (`tests/test_phase7.py`, UAT round 1 section). Full suite passes.

## Still for the store team (cannot be done by the developer)

1. **Try it themselves**: each store staff member does at least scenario 2 (issue + return) and the AGM scenario 6, on a store PC, and says whether the screens are clear. Wording and speed are only judged by the people who use them.
2. **Say which names are the same person** in the people list, and give employee IDs and phone numbers (the Overdue list shows phones).
3. **Review `exceptions.xlsx`** and the opening balance; at cut-over the real opening balance comes from the physical count (docs/go-live.md).
4. **Print** one report and one slip to the real printer / PDF and check the layout on paper.
5. **Restore on a second PC** (docs/backup-restore.md) – done here on the same PC only.
6. **Sign** [UAT-signoff.md](UAT-signoff.md).
