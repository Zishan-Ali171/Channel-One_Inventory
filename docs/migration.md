# Moving from Excel (Phase 6)

The original Excel folder is **never changed**. Every step below reads a frozen,
read-only copy (the *archive*), and every review file is written into that archive
folder, never into this project and never next to the originals.

## 1. Freeze the Excel files

```powershell
python manage.py legacy_archive "E:\zsn\Store Management" "E:\zsn\cstore-legacy-archive"
```

This copies every workbook into a dated folder (`excel-archive-YYYYMMDD-HHMMSS`),
checks each copy by SHA-256, marks the copies read-only and writes `MANIFEST.json`.
To check later that nobody changed the archive:

```powershell
python manage.py legacy_archive "E:\zsn\cstore-legacy-archive\excel-archive-…" - --verify
```

## 2. Dry run (saves nothing)

```powershell
python manage.py legacy_load "E:\zsn\cstore-legacy-archive\excel-archive-…"
```

It refuses an archive that no longer matches its manifest. It writes a
`migration-…-dryrun` folder inside the archive with:

| File | What to do with it |
|---|---|
| `exceptions.xlsx` | Every problem found (blank totals, columns that don't add up, dates like 1899-12-30 or in the future, quantities written as text, serials listed twice, issues with no recipient), each with file › sheet › row. The store team decides what is right; nothing is "fixed" automatically. |
| `catalog-mapping.xlsx` | The items of the latest Daily Summary, already in the **Items import** layout. Check the names, unit and tracking (Serial / Quantity), then import it. |
| `opening-balance.xlsx` | The latest Daily Summary's In Hand, Stock, MNT, Missing and Damage quantities in the **Opening balances import** layout. The sheet *Held – needs holders* lists the Issue / Correspondent / Out Station totals: those need one row per holder (from the issue registers) before they can be imported. |
| `serial-units.xlsx` | Serial numbers from *Daily Equipment Details*, to turn serialized items into one row per unit in the opening balance. |
| `summary.txt` | Counts. |

## 3. Import the catalogue and opening balance (in the app)

*Import from Excel* (menu): download a template or use the files above → upload →
the preview marks every problem → confirm. Nothing is saved before confirming.

* Items, People, Vendors: Super Admin, or a Store Manager with *Can import data*
  (their rows become proposals for the Super Admin to activate).
* Unit details and Opening balances: Super Admin only. Opening balances become
  **draft** Opening balance documents (one per holder). Review them under
  *Documents* and post them; only posting puts stock on the books.

## 4. Keep the old history searchable

When the review is done:

```powershell
python manage.py legacy_load "E:\zsn\cstore-legacy-archive\excel-archive-…" --apply
```

This stores the old daily sheets and every register row (receive register, issue
registers, correspondent sheets, satellite receivers, maintenance, lost & damage)
as **read-only history**, with the original text and its file › sheet › row. It
never changes stock balances. Running it again only adds rows not loaded before.
Search it under *Reports → Old Excel history*.

Release 2 workbooks (office IT, L-17 fixed assets) are archived but not read.

## Decision record

15 Dec 2026: old register rows are kept in a separate history table
(`LegacyRecord`) rather than converted into stock documents. Most rows use
free-text names that do not match a catalogue item, and converting them would
mean dropping or guessing. (Approved by the project owner; replaces the
`is_legacy` documents idea in the Phase 1 plan.)
