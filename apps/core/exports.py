"""Excel (.xlsx) export used by every grid and report (FR-EXP-01).

Values are written as plain values, never as formulas: text that starts with
=, +, -, @ (or a tab/CR) is stored as a text cell with Excel's "quote prefix"
so a malicious name such as "=HYPERLINK(...)" cannot run when the file is
opened, or later when someone edits the cell (spreadsheet formula injection).
"""

from datetime import date, datetime
from decimal import Decimal
from io import BytesIO

from django.http import HttpResponse
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
MAX_ROWS = 100_000
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def safe_cell(value):
    if value is None:
        return ""
    if isinstance(value, datetime):
        # Excel has no time zones: write Dhaka local time without tzinfo.
        return timezone.localtime(value).replace(tzinfo=None) if timezone.is_aware(value) else value
    if isinstance(value, (int, float, date)) and not isinstance(value, bool):
        return value
    if isinstance(value, Decimal):
        return float(value)  # a number Excel can add up, not text
    return str(value)


def _append(ws, values):
    ws.append([safe_cell(v) for v in values])
    for cell in ws[ws.max_row]:
        if isinstance(cell.value, str) and cell.value.startswith(FORMULA_PREFIXES):
            cell.data_type = "s"  # openpyxl would otherwise store "=..." as a formula
            cell.quotePrefix = True


def xlsx_response(filename, title, headers, rows, meta=()):
    """Build a one-sheet workbook. `meta` lines (e.g. filters used) go above the table."""
    wb = Workbook()
    ws = wb.active
    ws.title = title[:31]
    for line in meta:
        _append(ws, [line])
    if meta:
        ws.append([])
    _append(ws, headers)
    header_row = ws.max_row
    for cell in ws[header_row]:
        cell.font = Font(bold=True)
    count = 0
    for row in rows:
        if count >= MAX_ROWS:
            ws.append([f"Stopped after {MAX_ROWS} rows. Narrow the filter to export the rest."])
            break
        _append(ws, row)
        count += 1
    for idx, cell in enumerate(ws[header_row], start=1):
        letter = get_column_letter(idx)
        ws.column_dimensions[letter].width = min(max(12, len(str(cell.value or "")) + 4), 60)
        for c in ws[letter][header_row:]:
            if isinstance(c.value, datetime):
                c.number_format = "dd-mm-yyyy hh:mm:ss"
            elif isinstance(c.value, date):
                c.number_format = "dd-mm-yyyy"
    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
    buf = BytesIO()
    wb.save(buf)
    response = HttpResponse(buf.getvalue(), content_type=XLSX)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response.row_count = count
    return response
