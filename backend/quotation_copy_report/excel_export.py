"""Build the Excel file for the Quotation Copies page.

This file only knows about Excel. The route in the existing backend file passes
in the rows shown on the page and sends the returned bytes back to the browser.

Requires: pip install openpyxl
"""
from datetime import datetime
from io import BytesIO
from math import ceil

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

XLSX_MIME_TYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'

# Column heading, key in each row, and column width. Order here = order in Excel.
COLUMNS = (
    ('Name', 'name', 24),
    ('Date & time', 'created_at', 24),
    ('Type', 'type', 16),
    ('Currency', 'currency', 14),
    ('SKUs', 'skus', 70),
)

HEADER_HEIGHT = 34
ROW_HEIGHT = 22
LINE_HEIGHT = 15        # Extra height for each additional line of SKUs
MAX_ROW_HEIGHT = 409    # Excel does not allow taller rows
DATE_FORMAT = 'dd mmm yyyy, hh:mm AM/PM'

CENTERED = Alignment(horizontal='center', vertical='center', wrap_text=True)
HEADER_FONT = Font(name='Calibri', size=12, bold=True, color='FFFFFF')
HEADER_FILL = PatternFill('solid', fgColor='17395F')
BODY_FONT = Font(name='Calibri', size=11, color='14304F')
STRIPE_FILL = PatternFill('solid', fgColor='F5F8FC')
_LINE = Side(style='thin', color='D5DEE9')
BORDER = Border(left=_LINE, right=_LINE, top=_LINE, bottom=_LINE)


def build_quotation_copies_excel(rows):
    """Return a formatted .xlsx file, as bytes, with one line per quotation copy.

    Each row is a dictionary with: name, created_at, type, currency and skus.
    Raises ValueError when the rows are not in that shape.
    """
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError('Rows must be a list of quotation copies.')

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = 'Quotation Copies'

    _write_header(sheet)
    for row_number, row in enumerate(rows, start=2):
        _write_row(sheet, row_number, row)
    _finish_sheet(sheet)

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _write_header(sheet):
    """Write the taller, coloured heading row and set the column widths."""
    for index, (heading, _, width) in enumerate(COLUMNS, start=1):
        cell = sheet.cell(row=1, column=index, value=heading)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = CENTERED
        cell.border = BORDER
        sheet.column_dimensions[cell.column_letter].width = width
    sheet.row_dimensions[1].height = HEADER_HEIGHT


def _write_row(sheet, row_number, row):
    """Write one quotation copy, centred, with a light stripe on alternate rows."""
    for index, (_, key, _) in enumerate(COLUMNS, start=1):
        value = _cell_value(key, row.get(key))
        cell = sheet.cell(row=row_number, column=index, value=value)
        if isinstance(value, datetime):
            cell.number_format = DATE_FORMAT
        else:
            # Always plain text, so a value starting with "=" never runs as a formula.
            cell.data_type = 's'
        cell.font = BODY_FONT
        cell.alignment = CENTERED
        cell.border = BORDER
        if row_number % 2:
            cell.fill = STRIPE_FILL
    sheet.row_dimensions[row_number].height = _row_height(row)


def _cell_value(key, value):
    """Turn a page value into an Excel value: a real date, or clean text."""
    if key == 'created_at':
        try:
            # The page sends India time without a zone, e.g. 2026-12-25T17:43:00.
            return datetime.fromisoformat(value).replace(tzinfo=None)
        except (TypeError, ValueError):
            pass  # Not a readable date, so keep it as text below.
    if isinstance(value, list):
        value = ', '.join(str(item) for item in value)
    return ILLEGAL_CHARACTERS_RE.sub('', str(value or '—'))


def _row_height(row):
    """Return a row height that fits the longest wrapped value in the row."""
    lines = max(
        ceil(len(str(_cell_value(key, row.get(key)))) * 1.1 / width)
        for _, key, width in COLUMNS
        if key != 'created_at'
    )
    return min(ROW_HEIGHT + (lines - 1) * LINE_HEIGHT, MAX_ROW_HEIGHT)


def _finish_sheet(sheet):
    """Keep the heading visible, add Excel filters and set up printing."""
    sheet.freeze_panes = 'A2'
    sheet.auto_filter.ref = sheet.dimensions
    sheet.print_title_rows = '1:1'
    sheet.page_setup.orientation = 'landscape'
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
