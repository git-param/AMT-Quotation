"""Immutable file snapshots for each generated version of an order PI."""


def version_count(connection, invoice_id):
    return connection.execute(
        'SELECT COALESCE(MAX(version_no),0) FROM order_invoice_versions WHERE invoice_id=?',
        (invoice_id,),
    ).fetchone()[0]


def archive_invoice(connection, invoice, version_no, *, created_by=None, created_at=None):
    """Copy an invoice record into its immutable generation history."""
    values = dict(invoice)
    connection.execute(
        'INSERT INTO order_invoice_versions '
        '(invoice_id,order_id,version_no,reference,currency,snapshot_json,workbook,'
        'workbook_format,pdf,created_by,created_at) '
        "VALUES(?,?,?,?,?,?,?,?,?,?,COALESCE(?,strftime('%Y-%m-%dT%H:%M:%fZ','now'))) ",
        (values.get('invoice_id', values.get('id')), values['order_id'], version_no,
         values['reference'], values['currency'], values['snapshot_json'],
         values['workbook'], values.get('workbook_format') or 'xlsx', values.get('pdf'),
         created_by or values['created_by'], created_at or values.get('created_at')),
    )
    return version_no


def archive_generation(connection, invoice_id, order_id, reference, currency,
                       snapshot_json, workbook, workbook_format, pdf, user_id):
    """Record a completed generation, preserving the pre-version current file."""
    previous_version = version_count(connection, invoice_id)
    if previous_version == 0:
        current = connection.execute(
            'SELECT * FROM order_invoices WHERE id=? AND order_id=?',
            (invoice_id, order_id),
        ).fetchone()
        if current:
            archive_invoice(connection, current, 1)
            previous_version = 1
    version_no = previous_version + 1
    archive_invoice(connection, {
        'invoice_id': invoice_id,
        'order_id': order_id,
        'reference': reference,
        'currency': currency,
        'snapshot_json': snapshot_json,
        'workbook': workbook,
        'workbook_format': workbook_format,
        'pdf': pdf,
        'created_by': user_id,
    }, version_no, created_by=user_id)
    return version_no
