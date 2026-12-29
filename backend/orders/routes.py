"""Orders APIs using current client permissions and transactional writes."""

import json
import sqlite3
from uuid import uuid4

from flask import Blueprint, jsonify, request, send_file

from backend.client_leads.discovery import integer
from backend.common.auth import authenticated_required, get_current_user
from backend.config import FRONTEND_DIR
from backend.database import get_db
from backend.settings import user_pi_defaults
from backend.security.audit import record_action
from backend.enquiries.lines import serialize
from backend.enquiries.routes import editable_client, read_enquiry
from backend.orders.service import (
    STATUSES, copied_line, delivery, details, header, insert_lines,
    order_query, read_order, record_revision, save_delivery, order_line,
)

bp = Blueprint('orders', __name__)


@bp.route('/api/orders/pi-defaults')
@authenticated_required
def pi_defaults():
    connection = get_db()
    try:
        return jsonify(user_pi_defaults(connection, get_current_user()['id']))
    finally:
        connection.close()


@bp.route('/orders')
@authenticated_required
def order_page():
    """Serve searchable orders and separate create/edit/detail panels."""
    response = send_file(str(FRONTEND_DIR / 'orders' / 'orders.html'))
    # The client workspace embeds this page from the same origin.
    response.headers['X-Frame-Options'] = 'SAMEORIGIN'
    response.headers['Content-Security-Policy'] = "frame-ancestors 'self'"
    return response


@bp.route('/api/orders')
@authenticated_required
def list_orders():
    """Scope search, filters, sorting, counts and pagination identically."""
    try:
        page = integer(request.args.get('page', '1'), 'page', 1000000)
        size = integer(request.args.get('page_size', '25'), 'page size', 100)
        query, parameters = order_query(get_current_user())
        for key in ('client_id', 'enquiry_id'):
            if request.args.get(key):
                query += ' AND o.' + key + ' = ?'
                parameters.append(integer(request.args[key], key))
        status = request.args.get('status', 'all')
        if status not in ('all', *STATUSES):
            raise ValueError('Invalid order status.')
        if status != 'all':
            query += ' AND o.status = ?'
            parameters.append(status)
        exclude = request.args.get('exclude_drafts', '0')
        if exclude not in ('0', '1'):
            raise ValueError('Invalid draft filter.')
        if exclude == '1':
            query += " AND o.status != 'draft'"
        completion = request.args.get('completion', 'all')
        if completion not in ('all', 'pending', 'complete'):
            raise ValueError('Invalid completion filter.')
        if completion != 'all':
            query += " AND o.status " + ('=' if completion == 'complete' else '!=') + " 'completed'"
        search = request.args.get('q', '').strip()
        if len(search) > 200:
            raise ValueError('Search is limited to 200 characters.')
        if search:
            pattern = '%' + search.replace('!', '!!').replace(
                '%', '!%').replace('_', '!_') + '%'
            columns = ('o.reference', 'o.po_reference', 'o.pi_reference',
                       'l.name', 'l.company', 'e.reference')
            query += ' AND (' + ' OR '.join(
                column + " LIKE ? ESCAPE '!'" for column in columns) + ')'
            parameters.extend([pattern] * len(columns))
        sorts = {'date': 'o.order_date', 'reference': 'o.reference',
                 'created': 'o.created_at', 'status': 'o.status'}
        sort = request.args.get('sort', 'date')
        direction = request.args.get('direction', 'desc')
        if sort not in sorts or direction not in ('asc', 'desc'):
            raise ValueError('Invalid sorting option.')
    except ValueError as error:
        return jsonify(error=str(error)), 400
    connection = get_db()
    try:
        connection.execute('BEGIN')
        total = connection.execute(
            'SELECT COUNT(*) FROM (' + query + ')', parameters,
        ).fetchone()[0]
        rows = connection.execute(
            query + ' ORDER BY ' + sorts[sort] + ' ' + direction
            + ', o.id ' + direction + ' LIMIT ? OFFSET ?',
            [*parameters, size, (page - 1) * size],
        ).fetchall()
        return jsonify(orders=[dict(row) for row in rows], total=total,
                       page=page, pages=(total + size - 1) // size)
    finally:
        connection.close()


@bp.route('/api/orders/<int:order_id>/status', methods=['PUT'])
@authenticated_required
def change_order_status(order_id):
    """Move an authorized order between pending and complete independently of form edits."""
    connection = get_db()
    try:
        connection.execute('BEGIN IMMEDIATE')
        user = get_current_user()
        order = read_order(connection, user, order_id)
        if not order:
            return jsonify(error='PI not found.'), 404
        if not order['can_edit']:
            return jsonify(error='Client access is read-only.'), 403
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or set(data) != {'status'} or data['status'] not in ('draft', 'completed'):
            raise ValueError('Choose pending or complete for this order.')
        if order['status'] == 'cancelled':
            raise ValueError('Cancelled orders cannot be moved to pending or complete.')
        if data['status'] != order['status']:
            connection.execute("UPDATE client_orders SET status=?,updated_by=?,"
                "updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
                (data['status'], user['id'], order_id))
            record_revision(connection, order_id, user, 'edit')
        connection.commit()
        return jsonify(order=dict(read_order(connection, user, order_id)))
    except ValueError as error:
        return jsonify(error=str(error)), 400
    finally:
        connection.rollback();connection.close()


@bp.route('/api/orders/<int:order_id>')
@authenticated_required
def order_detail(order_id):
    """Read current snapshots and retained history only within client scope."""
    connection = get_db()
    try:
        connection.execute('BEGIN')
        order = read_order(connection, get_current_user(), order_id)
        if not order:
            return jsonify(error='PI not found.'), 404
        result = details(connection, order)
        result['pi_defaults'] = user_pi_defaults(connection, order['created_by'])
        result['revisions'] = [dict(row, snapshot=json.loads(
            row['snapshot_json'])) for row in connection.execute(
                'SELECT id, action, actor_user_id, created_at, snapshot_json '
                'FROM order_revisions WHERE order_id = ? ORDER BY id DESC',
                (order_id,),
            )]
        for revision in result['revisions']:
            revision.pop('snapshot_json')
        return jsonify(result)
    finally:
        connection.close()


@bp.route('/api/orders/<int:order_id>',methods=['DELETE'])
@authenticated_required
def delete_order(order_id):
    connection=get_db()
    try:
        connection.execute('BEGIN IMMEDIATE')
        user=get_current_user()
        order=read_order(connection,user,order_id)
        if not order:return jsonify(error='PI not found.'),404
        if not order['can_delete_order']:return jsonify(error='PI deletion is not permitted.'),403
        snapshot=details(connection,order)
        deleted_at=connection.execute("SELECT strftime('%Y-%m-%dT%H:%M:%fZ','now')").fetchone()[0]
        record_action('order_delete', 'order', order_id,
                      {'reference': order['reference'], 'client_id': order['client_id'],
                       'deleted_at': deleted_at, 'snapshot': snapshot},
                      actor=user, connection=connection)
        # A deleted PI must release its number. Remove dependent snapshots and
        # generated artifacts in FK order; the audit event above retains a log.
        connection.execute('DELETE FROM order_invoice_versions WHERE order_id=?',(order_id,))
        connection.execute('DELETE FROM invoice_previews WHERE order_id=?',(order_id,))
        connection.execute('DELETE FROM order_invoices WHERE order_id=?',(order_id,))
        connection.execute('DELETE FROM order_legacy_line_reviews WHERE order_id=?',(order_id,))
        connection.execute('DELETE FROM order_delivery_versions WHERE order_id=?',(order_id,))
        connection.execute('DELETE FROM order_revisions WHERE order_id=?',(order_id,))
        connection.execute('DELETE FROM order_sku_lines WHERE order_id=?',(order_id,))
        connection.execute('DELETE FROM client_orders WHERE id=?',(order_id,))
        connection.commit()
        return jsonify(message='PI and its saved records deleted. The deletion audit log was retained.')
    finally:connection.rollback();connection.close()


@bp.route('/api/orders/deletions')
@authenticated_required
def deletion_log():
    query,parameters=order_query(get_current_user(),include_deleted=True)
    try:
        for key in ('client_id','enquiry_id'):
            if request.args.get(key):
                query+=' AND o.'+key+'=?'
                parameters.append(integer(request.args[key],key))
    except ValueError as error:return jsonify(error=str(error)),400
    connection=get_db()
    try:
        rows=connection.execute("SELECT a.id,a.entity_id AS order_id,a.actor_name,a.created_at,"
            "json_extract(a.details,'$.reference') AS reference,json_extract(a.details,'$.deleted_at') AS deleted_at "
            "FROM audit_logs a WHERE a.action='order_delete' AND a.entity_type='order' AND EXISTS ("
            'SELECT 1 FROM ('+query+') visible WHERE CAST(visible.id AS TEXT)=a.entity_id) ORDER BY a.id DESC LIMIT 100',parameters).fetchall()
        return jsonify(deletions=[dict(row) for row in rows])
    finally:connection.close()


@bp.route('/api/orders', methods=['POST'])
@bp.route('/api/orders/<int:order_id>', methods=['PUT'])
@authenticated_required
def save_order(order_id=None):
    """Create copies atomically or edit details without reparenting."""
    connection = get_db()
    try:
        connection.execute('BEGIN IMMEDIATE')
        user = get_current_user()
        if not user:
            return jsonify(error='Not logged in'), 401
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise ValueError('Provide a JSON object.')
        old = read_order(connection, user, order_id) if order_id else None
        if order_id and not old:
            return jsonify(error='PI not found.'), 404
        if old and not old['can_edit']:
            return jsonify(error='Client access is read-only.'), 403
        if old:
            values = header({key: value for key, value in data.items()
                             if key != 'delivery'}, old)
            if (values['pi_reference'] != old['pi_reference']
                    and user['role'] not in ('admin', 'manager', 'sales_tl')):
                return jsonify(error='Only managers and Sales TLs can edit the PI number.'), 403
            client_id = old['client_id']
        else:
            enquiry_id = data.get('enquiry_id')
            if enquiry_id is not None:
                if type(enquiry_id) is not int:
                    raise ValueError('A valid enquiry_id is required.')
                integer(enquiry_id, 'enquiry ID')
                enquiry = read_enquiry(connection, user, enquiry_id)
                if not enquiry:
                    return jsonify(error='Enquiry not found.'), 404
                if not enquiry['can_edit']:
                    return jsonify(error='Client access is read-only.'), 403
                client_id = enquiry['client_id']
                if 'client_id' in data and (type(data['client_id']) is not int
                                            or data['client_id'] != client_id):
                    raise ValueError('Enquiry does not belong to this client.')
            else:
                client_id = data.get('client_id')
                if type(client_id) is not int:
                    raise ValueError('A valid client_id is required.')
                integer(client_id, 'client ID')
            client = editable_client(connection, user, client_id)
            if not client:
                return jsonify(error='Client not found.'), 404
            if not client['can_edit']:
                return jsonify(error='Client access is read-only.'), 403
            if not client['is_active']:
                raise ValueError('Reactivate the client to create orders.')
            values = header({key: value for key, value in data.items()
                             if key not in ('client_id', 'enquiry_id', 'delivery', 'lines',
                                            'source_line_ids')})
            if ('pi_reference' in data and values['pi_reference']
                    and user['role'] not in ('admin', 'manager', 'sales_tl')):
                return jsonify(error='Only managers and Sales TLs can set the PI number.'), 403
            if 'pi_reference' not in data:
                prefix = user_pi_defaults(connection, user['id'])['pi_prefix']
                if prefix:
                    values['pi_reference'] = prefix + '/'
        client = connection.execute(
            'SELECT * FROM client_leads WHERE id = ?', (client_id,),
        ).fetchone()
        previous = details(connection, old)['delivery'] if old else None
        if old and connection.execute(
                'SELECT 1 FROM order_invoices WHERE order_id = ? AND deleted_at IS NULL', (order_id,)).fetchone():
            legacy = connection.execute("SELECT 1 FROM order_invoices WHERE order_id=? AND workbook_format='xlsm' AND deleted_at IS NULL",(order_id,)).fetchone()
            if values['pi_date']!=old['pi_date'] or (legacy and values['pi_reference']!=old['pi_reference']):
                raise ValueError('Generated PI references and dates cannot be edited.')
        destination = None
        if not old or 'delivery' in data:
            destination = delivery(connection, client, data.get('delivery', {}),
                                   previous, values['status'] == 'draft' and
                                   (enquiry_id is None if not old else old['enquiry_id'] is None),
                                   values['destination'])
        if old:
            assignments = ', '.join(key + ' = ?' for key in values)
            connection.execute(
                'UPDATE client_orders SET ' + assignments
                + ', updated_by = ?, '
                "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                'WHERE id = ?',
                [*values.values(), user['id'], order_id],
            )
        else:
            ids = data.get('source_line_ids', [])
            items = data.get('lines', [])
            if (not isinstance(ids, list) or not isinstance(items, list)
                    or len(ids) + len(items) > 50
                    or any(type(item) is not int for item in ids)
                    or len(ids) != len(set(ids))):
                raise ValueError('Choose up to 50 unique source lines/items.')
            lines = [copied_line(connection, user, enquiry_id, item)
                     for item in ids] + [order_line(item) for item in items]
            columns = ', '.join(values)
            marks = ', '.join('?' for _ in values)
            cursor = connection.execute(
                'INSERT INTO client_orders (' + columns
                + ', reference, client_id, enquiry_id, created_by, '
                'updated_by) '
                'VALUES (' + marks + ', ?, ?, ?, ?, ?)',
                [*values.values(), 'NEW-' + uuid4().hex, client_id, enquiry_id,
                 user['id'], user['id']],
            )
            order_id = cursor.lastrowid
            connection.execute(
                'UPDATE client_orders SET reference = ? WHERE id = ?',
                (f'ORD-{order_id:06d}', order_id),
            )
            if lines or enquiry_id is not None or values['status'] != 'draft':
                insert_lines(connection, order_id, lines, user['id'])
        if destination:
            save_delivery(connection, order_id, destination, user['id'])
        if values['status'] != 'draft' and (not old or old['status'] == 'draft'):
            state = details(connection, read_order(connection, user, order_id))
            if not state['lines']:
                raise ValueError('Add at least one SKU line before confirming an order.')
            if not state['delivery']:
                raise ValueError('Complete delivery details before confirming an order.')
            delivery(connection, client, {}, state['delivery'], destination=values['destination'])
        from backend.orders.service import validate_order_pricing
        validate_order_pricing(connection,order_id,user)
        record_revision(connection, order_id, user,
                        'edit' if old else 'create')
        result = details(connection, read_order(connection, user, order_id))
        connection.commit()
        return jsonify(result), 200 if old else 201
    except ValueError as error:
        return jsonify(error=str(error)), 400
    except sqlite3.IntegrityError:
        return jsonify(error='Conflicting order or source line.'), 409
    finally:
        connection.rollback()
        connection.close()


@bp.route('/api/orders/<int:order_id>/lines')
@bp.route('/api/orders/<int:order_id>/lines/<int:line_id>')
@bp.route('/api/orders/<int:order_id>/lines', methods=['POST'])
@bp.route('/api/orders/<int:order_id>/lines/bulk', methods=['POST'])
@bp.route('/api/orders/<int:order_id>/lines/<int:line_id>',
          methods=['PUT', 'DELETE'])
@authenticated_required
def order_lines(order_id, line_id=None):
    """Manage independent SKU lines; removal retains state and revisions."""
    connection = get_db()
    try:
        connection.execute('BEGIN IMMEDIATE' if request.method != 'GET'
                           else 'BEGIN')
        user = get_current_user()
        if not user:
            return jsonify(error='Not logged in'), 401
        order = read_order(connection, user, order_id)
        if not order:
            return jsonify(error='PI not found.'), 404
        row = None
        if line_id is not None:
            row = connection.execute(
                'SELECT * FROM order_sku_lines WHERE id = ? AND order_id = ?',
                (line_id, order_id),
            ).fetchone()
            if not row:
                return jsonify(error='PI line not found.'), 404
        if request.method == 'GET':
            return jsonify(line=serialize(row)) if row else jsonify(
                details(connection, order))
        if not order['can_edit']:
            return jsonify(error='Client access is read-only.'), 403
        if row and not row['is_active']:
            return jsonify(error='Active order line not found.'), 404
        data = request.get_json(silent=True)
        if request.method == 'DELETE':
            if not order['can_delete_line']:
                return jsonify(error='SKU deletion is not permitted.'), 403
            connection.execute(
                'UPDATE order_sku_lines SET is_active = 0, updated_by = ?, '
                "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                'WHERE id = ?',
                (user['id'], line_id),
            )
            action = 'line_remove'
        elif request.method == 'PUT':
            values = order_line(data, row, allow_description_edit=True)
            if values['sku'].strip().lower()!=row['sku'].strip().lower() and connection.execute(
                    'SELECT 1 FROM order_sku_lines WHERE order_id=? AND id!=? '
                    'AND trim(sku)=? COLLATE NOCASE AND is_active=1',
                    (order_id,line_id,values['sku'].strip())).fetchone():
                raise ValueError(f"SKU {values['sku']} is already in the draft. "
                                 'Increase the quantity of the existing draft item instead.')
            if not row['manual_entry']:
                from decimal import Decimal
                from backend.orders.catalog import validate_stock
                existing_quantity=connection.execute('SELECT COALESCE(SUM(quantity_milli),0) FROM order_sku_lines WHERE order_id=? AND id!=? AND trim(sku)=? COLLATE NOCASE AND is_active=1',
                    (order_id,line_id,values['sku'])).fetchone()[0]
                validate_stock(values['sku'],Decimal(existing_quantity+values['quantity_milli'])/1000)
            connection.execute(
                'UPDATE order_sku_lines SET '
                + ', '.join(key + ' = ?' for key in values)
                + ', updated_by = ?, '
                "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                'WHERE id = ?',
                [*values.values(), user['id'], line_id],
            )
            action = 'line_edit'
        else:
            if request.path.endswith('/bulk'):
                if (not isinstance(data, dict) or set(data) != {'lines'}
                        or not isinstance(data['lines'], list)
                        or not 1 <= len(data['lines']) <= 50):
                    raise ValueError('Provide 1 to 50 complete SKU lines.')
                values = [order_line(item) for item in data['lines']]
            elif isinstance(data, dict) and set(data) == {'source_line_id'}:
                values = [copied_line(connection, user, order['enquiry_id'],
                                      data['source_line_id'])]
            else:
                values = [order_line(data)]
            insert_lines(connection, order_id, values, user['id'])
            action = 'line_create'
        connection.execute(
            'UPDATE client_orders SET updated_by = ?, '
            "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = ?",
            (user['id'], order_id),
        )
        from backend.orders.service import validate_order_pricing
        validate_order_pricing(connection,order_id,user)
        record_revision(connection, order_id, user, action)
        result = details(connection, read_order(connection, user, order_id))
        connection.commit()
        return jsonify(result), 201 if action == 'line_create' else 200
    except ValueError as error:
        return jsonify(error=str(error)), 400
    except sqlite3.IntegrityError:
        return jsonify(error='This source line is already on the order.'), 409
    finally:
        connection.rollback()
        connection.close()


@bp.route('/api/orders/<int:order_id>/discount', methods=['PUT', 'DELETE'])
@authenticated_required
def save_discount(order_id):
    from backend.orders.discounts import validate
    from backend.orders.invoices import calculate
    from decimal import Decimal
    connection = get_db()
    try:
        connection.execute('BEGIN IMMEDIATE')
        user = get_current_user()
        order = read_order(connection, user, order_id)
        if not order:
            return jsonify(error='PI not found.'), 404
        if not order['can_edit']:
            return jsonify(error='Client access is read-only.'), 403
        state = details(connection, order)
        data = request.get_json(silent=True) if request.method == 'PUT' else None
        if request.method == 'PUT' and data is None:
            raise ValueError('Provide discount details.')
        if request.method == 'PUT' and data:
            # Older orders have no catalog snapshot. Capture one for these
            # lines when their first customer discount is saved.
            missing = [line for line in state['lines']
                       if line.get('catalog_original_price') is None
                       and not line.get('manual_entry')]
            if missing:
                from backend.quotation_tool.shopify import fetch_skus_batch, get_inr_rate
                from backend.common.currencies import configured_rates
                try:
                    products = fetch_skus_batch([line['sku'] for line in missing])
                except Exception:
                    products = {}
                factors = {'USD': Decimal('1'), **{
                    code: Decimal(str(value)) for code, value in
                    configured_rates(connection).items() if value is not None}}
                if 'INR' not in factors:
                    quoted = get_inr_rate()
                    if quoted is not None:
                        factors['INR'] = Decimal(str(quoted))
                for line in missing:
                    product = products.get(line['sku'].strip().upper()) or {}
                    original, sale = product.get('price'), product.get('sale_price')
                    factor = factors.get(line['currency'])
                    if original is None or factor is None:
                        continue
                    try:
                        original = Decimal(str(original))
                        sale = Decimal(str(sale)) if sale is not None else None
                        if not original.is_finite() or original < 0:
                            continue
                        from decimal import ROUND_HALF_UP
                        original = (original * factor).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
                        sale = ((sale * factor).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
                                if sale is not None and sale.is_finite() and sale >= 0
                                else None)
                        from backend.enquiries.lines import number
                        original_minor = number(format(original, '.2f'), 2, Decimal('999999999.99'))
                        sale_minor = (number(format(sale, '.2f'), 2, Decimal('999999999.99'))
                                      if sale is not None else None)
                        connection.execute(
                            'UPDATE order_sku_lines SET catalog_original_price_minor=?, '
                            'catalog_sale_price_minor=? WHERE id=? AND order_id=?',
                            (original_minor, sale_minor, line['id'], order_id))
                        line['catalog_original_price'] = format(original, '.2f')
                        line['catalog_sale_price'] = format(sale, '.2f') if sale is not None else None
                    except (ValueError, ArithmeticError):
                        continue
        from backend.common.currencies import configured_rates, conversion_rates
        source_currencies = {line['currency'] for line in state['lines']}
        needs_conversion = any(code != order['currency'] for code in source_currencies)
        rates = (conversion_rates(source_currencies | {order['currency']}) if needs_conversion
                 else {'USD': '1', **configured_rates(connection)})
        discount = validate(data, state['lines'], rates)
        state['order']['discount'] = discount
        if discount:
            calculate(state, order['currency'], rates if needs_conversion else None, Decimal(0))
        connection.execute('UPDATE client_orders SET discount_json=?, updated_by=?, '
            "updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
            (json.dumps(discount), user['id'], order_id))
        record_revision(connection, order_id, user, 'edit')
        result = details(connection, read_order(connection, user, order_id))
        connection.commit()
        return jsonify(result)
    except ValueError as error:
        return jsonify(error=str(error)), 400
    finally:
        connection.rollback()
        connection.close()


@bp.route('/api/orders/<int:order_id>/line-commercial-details', methods=['PUT'])
@authenticated_required
def save_commercial_details(order_id):
    """Save explicitly reviewed PI fields atomically without changing prices."""
    connection = get_db()
    try:
        connection.execute('BEGIN IMMEDIATE')
        user = get_current_user()
        if not user:
            return jsonify(error='Not logged in'), 401
        order = read_order(connection, user, order_id)
        if not order:
            return jsonify(error='PI not found.'), 404
        if not order['can_edit']:
            return jsonify(error='Client access is read-only.'), 403
        data = request.get_json(silent=True)
        if (not isinstance(data, dict) or set(data) != {'lines'}
                or not isinstance(data['lines'], list) or not 1 <= len(data['lines']) <= 50):
            raise ValueError('Provide commercial details for 1 to 50 SKU lines.')
        seen = set()
        for item in data['lines']:
            if (not isinstance(item, dict) or set(item) != {'id', 'hsn_code', 'item_condition'}
                    or type(item['id']) is not int
                    or not 1 <= item['id'] <= 9223372036854775807 or item['id'] in seen):
                raise ValueError('Provide unique line IDs, HSN codes and item conditions.')
            seen.add(item['id'])
            row = connection.execute('SELECT * FROM order_sku_lines '
                'WHERE order_id = ? AND id = ? AND is_active = 1', (order_id, item['id'])).fetchone()
            if not row:
                raise ValueError('One or more active SKU lines are unavailable in this order.')
            values = order_line({key: item[key] for key in ('hsn_code', 'item_condition')}, row)
            connection.execute('UPDATE order_sku_lines SET hsn_code = ?, item_condition = ?, '
                "updated_by = ?, updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = ?",
                (values['hsn_code'], values['item_condition'], user['id'], row['id']))
        connection.execute('UPDATE client_orders SET updated_by = ?, '
            "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = ?", (user['id'], order_id))
        record_revision(connection, order_id, user, 'line_edit')
        result = details(connection, read_order(connection, user, order_id))
        connection.commit()
        return jsonify(result)
    except ValueError as error:
        return jsonify(error=str(error)), 400
    finally:
        connection.rollback()
        connection.close()


@bp.route('/api/orders/<int:order_id>/legacy-enquiry')
@authenticated_required
def historical_enquiry(order_id):
    """Keep original commercial records reviewable inside their client workspace."""
    connection = get_db()
    try:
        connection.execute('BEGIN')
        order = read_order(connection, get_current_user(), order_id)
        if not order or order['enquiry_id'] is None:
            return jsonify(error='Historical enquiry not found.'), 404
        enquiry = connection.execute('SELECT * FROM client_enquiries WHERE id = ?',
                                     (order['enquiry_id'],)).fetchone()
        lines = [serialize(row) for row in connection.execute(
            'SELECT * FROM enquiry_sku_lines WHERE enquiry_id = ? ORDER BY id',
            (order['enquiry_id'],))]
        return jsonify(enquiry=dict(enquiry), lines=lines)
    finally:
        connection.close()


@bp.route('/api/orders/<int:order_id>/legacy-lines/<int:source_id>/review', methods=['POST'])
@authenticated_required
def review_legacy_line(order_id, source_id):
    """Explicitly map a fractional historical quantity to a reviewed order line."""
    connection = get_db()
    try:
        connection.execute('BEGIN IMMEDIATE')
        user = get_current_user()
        order = read_order(connection, user, order_id)
        if not order:
            return jsonify(error='PI not found.'), 404
        if not order['can_edit']:
            return jsonify(error='Client access is read-only.'), 403
        data = request.get_json(silent=True)
        if (not isinstance(data, dict) or set(data) != {'replacement_line_id'}
                or type(data['replacement_line_id']) is not int):
            raise ValueError('Choose a replacement SKU line from this order.')
        state = details(connection, order)
        if not any(line['id'] == source_id for line in state['legacy_lines_requiring_review']):
            raise ValueError('No pending historical quantity review for this line.')
        if not any(line['id'] == data['replacement_line_id'] for line in state['lines']):
            raise ValueError('Choose an active replacement line belonging to this order.')
        connection.execute('INSERT INTO order_legacy_line_reviews '
            '(order_id, source_line_id, replacement_line_id, reviewed_by) VALUES (?, ?, ?, ?)',
            (order_id, source_id, data['replacement_line_id'], user['id']))
        record_action('legacy_quantity_review', 'order', order_id,
                      {'source_line_id': source_id, **data}, actor=user,
                      connection=connection)
        record_revision(connection, order_id, user, 'edit')
        result = details(connection, read_order(connection, user, order_id))
        connection.commit()
        return jsonify(result)
    except ValueError as error:
        return jsonify(error=str(error)), 400
    finally:
        connection.rollback()
        connection.close()


# Imported after blueprint and routes are defined to avoid a circular dependency.
from backend.orders import invoices  # noqa: E402,F401
from backend.orders import pi_preview  # noqa: E402,F401
from backend.orders import pi_search  # noqa: E402,F401
