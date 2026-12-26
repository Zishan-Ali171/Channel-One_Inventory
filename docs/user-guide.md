# User guide – Channel One Technical Store

> **Full step-by-step manual with pictures (print it for the store desk):** [manual/Store-Manager-Manual.pdf](manual/Store-Manager-Manual.pdf)

For the store team, the AGM and the Super Admin. One page per task; the menu is on
the left of every screen.

## The one rule to remember

**Nothing changes in stock until you post.** Every movement is a *document*:
you create a draft, add lines, check *Review & post*, and press **Post now**. A posted
document is never edited. If it was wrong, open it and use **Correct a mistake**
(Super Admin, or a manager given that right): the system prepares the exact opposite
document (a *reversal*) for you to review and post, and both stay on record.

## Signing in

Use your own username. Five wrong passwords lock the account for 15 minutes; the
Super Admin can set a temporary password. After 30 minutes without activity you are
signed out (you get a warning two minutes before).

## Who can do what

| | Store Manager | Management | AGM (Management + approver) | Super Admin |
|---|---|---|---|---|
| See stock, reports, documents | ✔ | ✔ | ✔ | ✔ |
| Issue, return, receive, maintenance, incidents | ✔ | – | – | ✔ |
| Approve write-offs / adjustments | – | – | ✔ | ✔ |
| Users, settings, backups | – | – | – | ✔ |

Costs are shown only to users given that right.

## Daily tasks

### See today's stock

*Stock (Daily Summary)*: the same columns as the old Excel sheet. **In Hand is
calculated**, never typed. Choose *As of* to see any past date and time. *Export to
Excel* gives the familiar sheet.

### Issue equipment

![Documents page](images/01-documents.jpg)

1. *Documents → + Issue*.
2. Choose the **kind**: *Permanent* (until the employee leaves), *Temporary* (short
   loan, needs an expected return time), *District correspondent*, or *Out Station*
   (needs the district and expected return).
3. Choose who it is **issued to** → *Continue to lines*.

   ![New issue](images/02-new-issue.jpg)

4. In *Add a line*, **scan or type** a serial, asset tag, item code or name. For a
   camera or other serialized item you can also type its code and pick the unit from
   the list. Press **Enter** to add the line.

   ![Lines](images/03-draft-lines.jpg)

5. *Review & post* shows exactly what will change → **Post now**.

   ![Review](images/04-review.jpg) ![Posted](images/05-posted.jpg)

6. *Print slip* for the signature.

### Return equipment

*Documents → + Return*, choose who is returning → the screen lists **everything that
person holds**. Tick what came back, choose where each goes (In Hand, Stock, Damage
or Maintenance), *Add ticked items*, then *Review & post*. Partial returns are fine:
the rest stays with the holder.

![Return](images/06-return.jpg)

### Memory cards

*Memory Cards*: one click to issue a card to a reporter and one click to take it back.
*Reports → Daily Memory Card report* replaces the Excel card sheet.

### Receive new stock

*+ Receipt*: vendor, challan/invoice number, then the items. Serialized items need one
serial per unit (scan them one after another). Attach the challan or invoice (PDF,
JPG or PNG) before posting.

### Maintenance

*+ Maintenance out* (problem, technician) when something goes for repair;
*+ Maintenance in* when it comes back (to In Hand, Stock or Damage).

### Lost or damaged

*+ Incident (missing / damaged)*: what, where, when, reporter. If it turns up:
*+ Recovery*. If it is gone for good: *+ Write-off* → **Submit for approval**; the AGM
approves or rejects (a rejection always has a reason).

### In Hand ⇄ Stock

*+ Status change* moves items between *In Hand* (ready to use) and *Stock* (kept aside).

### Someone leaves the company

*Holders / Exit* → the person → *Exit clearance* (print and sign). Return everything,
then ask the Super Admin to *Mark as left*. The system refuses while they still hold
anything (the Super Admin can override with a reason).

### Overdue returns

*Overdue returns* lists temporary and out-station issues past their expected return,
with the holder's phone number.

## Reports

*Reports*: 18 reports, each with filters, *Print / PDF* and *Export to Excel*. Every
export is recorded in the audit log. *Old Excel history* searches the registers kept
from before this system.

## For the AGM

The *Approvals* menu shows a number when documents wait for you. Open one, check
the lines and attachments, then *Approve* or *Reject* (give a reason). You cannot
approve a document you created.

## For the Super Admin

* *Users*: create accounts, set roles and rights, set a temporary password (this
  also unlocks a locked-out user), deactivate (with a reason). Accounts are never deleted.
* *Holders / Exit*: activate people and vendors proposed by Store Managers; *Mark as left*.
* *Categories*: edit or deactivate. Store Managers and the Super Admin can both add a new
  category with *+ New*; it is usable at once and gets the next free letter.
* *Approval rules*: which document types need AGM approval.
* *Import from Excel*: templates with preview before saving (docs/migration.md).
* *Audit log* and *User activity*: who did what, including after-hours activity.
* *Backups*: *Back up now* and the backup history (docs/backup-restore.md).
* *System health*: results of the nightly checks; the dashboard warns you if a check
  or backup failed or did not run.
