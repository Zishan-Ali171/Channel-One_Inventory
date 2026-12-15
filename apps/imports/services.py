"""Upload → preview → confirm (FR-IMP-02)."""

import hashlib
import zipfile
from io import BytesIO

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from apps.accounts.permissions import has_cap
from apps.audit.services import record

from .models import ImportBatch
from .specs import SPECS, build_opening_drafts

MAX_ROWS = 5000
XLSX_MAGIC = b"PK\x03\x04"


class ImportProblem(Exception):
    """A problem with the whole file (not with one row)."""


def can_import(user, kind):
    spec = SPECS[kind]
    if spec.super_only:
        return has_cap(user, "manage_masterdata")
    return has_cap(user, "import") or has_cap(user, "manage_masterdata")


def template_workbook(kind):
    spec = SPECS[kind]
    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    ws.append([c.header + (" *" if c.required else "") for c in spec.columns])
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="E2E8F0")
    for idx, col in enumerate(spec.columns, start=1):
        ws.column_dimensions[ws.cell(row=1, column=idx).column_letter].width = max(14, len(col.header) + 6)
    if kind == "ITEMS":
        dv = DataValidation(type="list", formula1='"Serial,Quantity"', allow_blank=False)
        ws.add_data_validation(dv)
        dv.add("G2:G2000")
    ws.freeze_panes = "A2"
    help_ws = wb.create_sheet("How to fill")
    help_ws.append([f"{ImportBatch.Kind(kind).label} – import template"])
    help_ws["A1"].font = Font(bold=True)
    help_ws.append(
        ["Fill the 'Data' sheet, one row per record. Columns marked * are required. Do not rename the headers."]
    )
    help_ws.append(
        ["After uploading you will see a preview with every problem marked. Nothing is saved until you confirm."]
    )
    help_ws.append([])
    help_ws.append(["Column", "Required", "Notes"])
    for c in spec.columns:
        help_ws.append([c.header, "Yes" if c.required else "", c.help])
    help_ws.column_dimensions["A"].width = 22
    help_ws.column_dimensions["C"].width = 80
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _header_key(spec, header):
    h = str(header or "").replace("*", "").strip().lower()
    for c in spec.columns:
        if c.header.lower() == h:
            return c.key
    return None


def parse_upload(kind, upload):
    """Read the 'Data' sheet into raw row dicts. Raises ImportProblem for file-level problems."""
    spec = SPECS[kind]
    data = upload.read(settings.ATTACHMENT_MAX_BYTES + 1)
    if len(data) > settings.ATTACHMENT_MAX_BYTES:
        raise ImportProblem("The file is too large.")
    if not data.startswith(XLSX_MAGIC):
        raise ImportProblem("This is not an Excel .xlsx file.")
    try:
        wb = load_workbook(BytesIO(data), read_only=True, data_only=True)
    except (zipfile.BadZipFile, KeyError, ValueError, OSError) as exc:
        raise ImportProblem("The Excel file could not be read.") from exc
    ws = wb["Data"] if "Data" in wb.sheetnames else wb.worksheets[0]
    rows_iter = ws.iter_rows(values_only=True)
    header = next(rows_iter, None) or ()
    keys = [_header_key(spec, h) for h in header]
    missing = [c.header for c in spec.columns if c.required and c.key not in keys]
    if missing:
        raise ImportProblem("Missing column(s): " + ", ".join(missing) + ". Use the downloadable template.")
    rows = []
    for n, values in enumerate(rows_iter, start=2):
        if values is None or all(v in (None, "") for v in values):
            continue
        if len(rows) >= MAX_ROWS:
            raise ImportProblem(f"More than {MAX_ROWS} rows. Split the file.")
        rows.append({"row": n, "values": {k: _plain(v) for k, v in zip(keys, values, strict=False) if k}})
    wb.close()
    if not rows:
        raise ImportProblem("The Data sheet has no rows.")
    return rows, hashlib.sha256(data).hexdigest()


def _plain(v):
    """JSON-safe raw value (dates kept as ISO text)."""
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return v


def _restore(v):
    from datetime import datetime

    if isinstance(v, str) and len(v) >= 10 and v[4] == "-" and v[7] == "-":
        try:
            return datetime.fromisoformat(v)
        except ValueError:
            return v
    return v


def validate(kind, rows, user):
    """Fill row['errors'] for every row. Returns cleaned rows [(row_no, cleaned)] for the valid ones."""
    spec = SPECS[kind]
    seen, cleaned = set(), []
    for r in rows:
        c, errors = spec.clean({k: _restore(v) for k, v in r["values"].items()}, seen)
        r["errors"] = errors
        if not errors:
            cleaned.append((r["row"], c))
    if kind == "OPENING" and cleaned:
        # Run the real posting rules on a throw-away draft, so the preview shows exactly what will fail.
        sid = transaction.savepoint()
        try:
            line_errors, _docs = build_opening_drafts(cleaned, user)
        finally:
            transaction.savepoint_rollback(sid)
        for r in rows:
            if r["row"] in line_errors:
                r["errors"].append(line_errors[r["row"]])
        cleaned = [(n, c) for n, c in cleaned if n not in line_errors]
    return cleaned


@transaction.atomic
def create_batch(kind, upload, user):
    rows, digest = parse_upload(kind, upload)
    validate(kind, rows, user)
    batch = ImportBatch.objects.create(
        kind=kind, file_name=upload.name[:200], sha256=digest, rows=rows, created_by=user
    )
    record(
        action="IMPORT_UPLOAD",
        module="imports",
        user=user,
        object_type="import_batch",
        object_id=batch.pk,
        object_repr=f"{batch.get_kind_display()}: {upload.name[:120]}",
        after={"rows": len(rows), "rows_with_errors": batch.error_rows, "sha256": digest},
    )
    return batch


def confirm(batch, user, valid_only):
    """Save the batch. All-or-nothing unless `valid_only`. Returns the result dict."""
    with transaction.atomic():
        batch = ImportBatch.objects.select_for_update().get(pk=batch.pk)
        if batch.state != ImportBatch.State.PREVIEW:
            raise ImportProblem("This import was already confirmed or discarded.")
        if batch.created_by_id != user.pk:
            raise ImportProblem("Only the person who uploaded the file can confirm it.")
        rows = batch.rows
        cleaned = validate(batch.kind, rows, user)  # data may have changed since the preview
        bad = [r for r in rows if r["errors"]]
        if bad and not valid_only:
            batch.rows = rows
            batch.save(update_fields=["rows"])
            return {"ok": False, "message": f"{len(bad)} row(s) have problems. Fix the file or import valid rows only."}
        if not cleaned:
            return {"ok": False, "message": "There are no valid rows to import."}
        spec = SPECS[batch.kind]
        proposing = not has_cap(user, "manage_masterdata")
        created = []
        if batch.kind == "OPENING":
            errors, docs = build_opening_drafts(cleaned, user)
            if errors:
                raise ImportProblem("Some rows failed while saving; nothing was imported. Upload the file again.")
            created = [d.pk for d in docs]
        else:
            for row_no, c in cleaned:
                obj, changes = spec.save(c, user, proposing)
                created.append(obj.pk)
                _audit_row(batch, user, obj, changes, proposing, row_no)
        result = {
            "ok": True,
            "imported": len(cleaned),
            "skipped": len(bad),
            "ids": created[:500],
            "proposed": proposing and batch.kind in ("ITEMS", "PEOPLE", "VENDORS"),
        }
        batch.state = ImportBatch.State.IMPORTED
        batch.result = result
        batch.rows = rows
        batch.finished_at = timezone.now()
        batch.save()
        record(
            action="IMPORT_CONFIRM",
            module="imports",
            user=user,
            object_type="import_batch",
            object_id=batch.pk,
            object_repr=batch.get_kind_display(),
            after={"imported": len(cleaned), "skipped_rows": [r["row"] for r in bad][:200], "valid_only": valid_only},
        )
    return result


def _audit_row(batch, user, obj, changes, proposing, row_no):
    """One audit entry per saved record, like the manual screens (module masterdata)."""
    name = {"AssetUnit": "UNIT"}.get(type(obj).__name__, type(obj).__name__.upper())  # same names as the screens
    if changes is None:  # created
        action = f"{name}_{'PROPOSE' if proposing else 'CREATE'}"
        before, after = None, {"via": f"import #{batch.pk} row {row_no}"}
    elif changes:
        action = f"{name}_UPDATE"
        before = {k: str(v[0]) for k, v in changes.items()}
        after = {k: str(v[1]) for k, v in changes.items()} | {"via": f"import #{batch.pk} row {row_no}"}
    else:
        return
    record(
        action=action,
        module="masterdata",
        user=user,
        object_type=type(obj)._meta.model_name,
        object_id=obj.pk,
        object_repr=str(obj)[:200],
        before=before,
        after=after,
    )


def discard(batch, user):
    with transaction.atomic():
        batch = ImportBatch.objects.select_for_update().get(pk=batch.pk)
        if batch.state != ImportBatch.State.PREVIEW:
            raise ImportProblem("This import was already confirmed or discarded.")
        batch.state = ImportBatch.State.DISCARDED
        batch.finished_at = timezone.now()
        batch.save(update_fields=["state", "finished_at"])
        record(action="IMPORT_DISCARD", module="imports", user=user, object_type="import_batch", object_id=batch.pk)
