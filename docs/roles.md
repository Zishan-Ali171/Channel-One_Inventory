# Roles and permissions

Permissions are defined in one place, `apps/accounts/permissions.py`, and checked
on the server for every page and action. Hidden buttons are only a convenience.

| Capability | Super Admin | Store Manager | Management / Auditor |
|---|:-:|:-:|:-:|
| Manage users, settings, backups, master data | ✔ | – | – |
| View stock and records | ✔ | ✔ | ✔ |
| Issue / return / move stock (Phase 4) | ✔ | ✔ | – (read-only) |
| Request adjustment | ✔ | ✔ | – |
| Approve (write-off, adjustment…) | ✔ | – | with **Approver** flag (AGM) |
| Request reversal of a posted document | ✔ | with **Reversal** flag | – |
| Import Excel data | ✔ | with **Import** flag | – |
| See purchase costs | ✔ | with **Costs** flag | with **Costs** flag |
| Export / print reports | ✔ | ✔ | ✔ |
| Audit log | all entries | own actions only | all entries |

Additional safeguards:
- Nobody can approve their own document (Phase 4).
- A user cannot deactivate themselves or remove their own Super Admin role.
- At least one active Super Administrator must always remain.
- Users are deactivated, never deleted, so their history stays intact.
