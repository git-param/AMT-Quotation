"""Export route for backend/audit/routes.py. Paste these parts in; do not import this file."""

# 1. Add with the other imports at the top of routes.py.
from flask import Response, jsonify, request

from backend.quotation_copy_report.excel_export import XLSX_MIME_TYPE, build_quotation_copies_excel


# 2. Add below the existing /api/quotation-copies function.
#    Repeat any login or permission decorator that function has.
@bp.route('/api/quotation-copies/export', methods=['POST'])
def export_quotation_copies():
    """Return the rows shown on the Quotation Copies page as an Excel file."""
    payload = request.get_json(silent=True)
    rows = payload.get('rows') if isinstance(payload, dict) else None
    try:
        content = build_quotation_copies_excel(rows)
    except ValueError as error:
        return jsonify(error=str(error)), 400
    return Response(content, mimetype=XLSX_MIME_TYPE)
