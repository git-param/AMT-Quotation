"""PI validation, client-scoped queries and immutable delivery snapshots."""
from backend.common.currencies import CURRENCIES

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import json
import re

from backend.client_leads.details import address, email, phone, text
from backend.client_leads.routes import delete_scope, edit_scope, visibility
from backend.enquiries.lines import number, serialize, validated as validate_line
from backend.enquiries.routes import read_enquiry
from backend.orders.parties import TEXT_FIELDS, text_delivery

STATUSES = ('draft', 'confirmed', 'processing', 'dispatched', 'completed',
            'cancelled')
ITEM_CONDITIONS = ('Used / Second Hand', 'New / Surplus', 'Refurbished', 'For part')
ITEM_UOMS = ('PCs', 'Lot', 'Kit', 'set')


def canonical_item_condition(value):
    value = str(value or '').strip().lower()
    if 'used' in value or 'second hand' in value:
        return ITEM_CONDITIONS[0]
    if 'new' in value or 'surplus' in value:
        return ITEM_CONDITIONS[1]
    if 'refurb' in value:
        return ITEM_CONDITIONS[2]
    if 'part' in value:
        return ITEM_CONDITIONS[3]
    return ''
FIELDS = {'order_date': 10, 'pi_date': 10, 'po_reference': 100,
          'pi_reference': 100, 'payment_terms': 2000, 'delivery_terms': 500,
          'delivery_time': 200, 'dispatch_method': 200, 'notes': 5000,
          'status': 20, 'currency': 3, 'destination': 200,
          'shipping_charges': 30, 'bank_charges': 30}


def pi_line_requirements(lines):
    """Expose missing commercial fields before the user attempts PI issuance."""
    return [{'id': line['id'], 'sku': line['sku'],
             'fields': [key for key in ('hsn_code', 'item_condition') if not line.get(key)]}
            for line in lines if not line.get('hsn_code') or not line.get('item_condition')]


def order_line(data, existing=None, allow_description_edit=False):
    """Extend established decimal line validation with commercial fields."""
    extra = {'hsn_code': 20, 'item_condition': 100, 'uom': 30,
             'catalog_original_price': 30, 'catalog_sale_price': 30}
    if not isinstance(data, dict):
        raise ValueError('Provide a SKU line object.')
    manual_entry = data.get('manual_entry', dict(existing).get('manual_entry', 0) if existing else 0)
    if type(manual_entry) is bool:
        manual_entry = int(manual_entry)
    if type(manual_entry) is not int or manual_entry not in (0, 1):
        raise ValueError('Invalid manual SKU entry flag.')
    values = validate_line({k: v for k, v in data.items() if k not in extra and k != 'manual_entry'}, existing)
    old = serialize(existing) if existing else {}
    for key, limit in extra.items():
        if key.startswith('catalog_'):
            raw = data.get(key, old.get(key))
            values[key + '_minor'] = (None if raw in (None, '') else
                number(raw, 2, Decimal('999999999.99')))
            continue
        values[key] = text(data.get(key, old.get(key, 'PCs' if key == 'uom' else '')),
                           limit, key)
    if values['item_condition'] and values['item_condition'] not in ITEM_CONDITIONS:
        raise ValueError('Choose a valid item condition from the list.')
    if not values['uom']:
        raise ValueError('Unit of measure is required.')
    if values['uom'] not in ITEM_UOMS and (existing is None or 'uom' in data):
        raise ValueError('Choose PCs, Lot, Kit or set as the unit of measure.')
    values['manual_entry'] = manual_entry
    from flask import has_request_context
    if existing is not None and has_request_context():
        from backend.common.auth import get_current_user
        from backend.orders.policy import check_line_edit
        check_line_edit(values,existing,get_current_user(),allow_description_edit=allow_description_edit)
    return values


def order_query(user, include_deleted=False):
    """Use original client ownership and current grants for every order."""
    scope, parameters = visibility(user)
    edit, edit_parameters = edit_scope(user)
    deletion, delete_parameters = delete_scope(user)
    line_deletion, line_delete_parameters = line_delete_scope(user)
    query = (
        'SELECT o.*, l.name AS client_name, l.company AS client_company, '
        'e.reference AS enquiry_reference, '
        'e.deleted_at AS enquiry_deleted_at, '
        'u.username AS owner_name, oc.username AS creator_name, '
        '(' + edit + ') AS can_edit, (' + deletion + ') AS can_delete, '
        '(' + line_deletion + ') AS can_delete_line, '
        '((' + deletion + ') OR o.created_by=? OR l.created_by=?) AS can_delete_order '
        'FROM client_orders o JOIN client_leads l ON l.id = o.client_id '
        'JOIN users u ON u.id = l.created_by '
        'JOIN users oc ON oc.id = o.created_by '
        'LEFT JOIN client_enquiries e ON e.id = o.enquiry_id WHERE (' + scope + ')'
    )
    if not include_deleted:query += ' AND o.deleted_at IS NULL'
    return query, (edit_parameters + delete_parameters + line_delete_parameters
                   + delete_parameters + [user['id'],user['id']] + parameters)


def line_delete_scope(user):
    """Treat SKU removal as an edit allowed to every client editor."""
    return edit_scope(user)


def read_order(connection, user, order_id):
    """Unknown and inaccessible orders share the same missing result."""
    query, parameters = order_query(user)
    return connection.execute(query + ' AND o.id = ?',
                              [*parameters, order_id]).fetchone()


def header(data, existing=None):
    """Validate editable fields; parent links and reference are fixed."""
    if not isinstance(data, dict) or set(data) - set(FIELDS):
        raise ValueError('Invalid fields; ownership and links are immutable.')
    old = dict(existing) if existing else {
        'delivery_terms':'DAP','delivery_time':'4 to 6 business days','dispatch_method':'DHL/Fedex/Aramex'}
    values = {key: text(data.get(key, old.get(key, '')), limit, key)
              for key, limit in FIELDS.items() if key not in ('shipping_charges', 'bank_charges')}
    if values['delivery_terms'] not in ('DAP', 'EXW'):
        raise ValueError('Choose DAP or Ex-work delivery terms.')
    values['shipping_minor'] = number(data.get('shipping_charges', format(
        Decimal(old.get('shipping_minor', 0)) / 100, '.2f')), 2,
        Decimal('999999999.99'))
    values['bank_charges_minor'] = number(data.get('bank_charges', format(
        Decimal(old.get('bank_charges_minor', 0)) / 100, '.2f')), 2,
        Decimal('999999999.99'))
    values['status'] = values['status'] or 'draft'
    if values['destination'].strip().upper()=='INDIA':values['currency']='INR'
    if values['status'] not in STATUSES:
        raise ValueError('Choose a valid order status.')
    if values['currency'] not in CURRENCIES:
        raise ValueError('Choose USD, INR, AED, GBP, EUR or SGD currency.')
    for key in ('order_date', 'pi_date'):
        if not values[key] and key == 'pi_date':
            continue
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', values[key]):
            raise ValueError(key + ' must use YYYY-MM-DD.')
        try:
            date.fromisoformat(values[key])
        except ValueError as error:
            raise ValueError('Enter a valid ' + key) from error
    return values


def party(value, required=False):
    """Reuse CRM contact validators for separate order-only parties."""
    fields = {'name', 'email', 'phone', 'pic', 'gst_number', 'address'}
    if not isinstance(value, dict) or set(value) - fields:
        raise ValueError('Invalid party details.')
    result = {key: text(value.get(key, ''), 200, key) for key in fields - {'address'}}
    if 'address' in value:
        result['address'] = address(value['address'])
    result['email'] = email(value.get('email', ''))
    result['phone'] = phone(value.get('phone', ''))
    if (required or any(result.values())) and not result['name']:
        raise ValueError('A legal party name is required.')
    return result


def delivery(connection, client, data, old=None, draft=False, destination=''):
    """Copy a selected saved address or accept a private order address."""
    fields = {'billing_address', 'shipping_address', 'consignee', 'buyer',
              'notify_party', 'instructions', 'saved_address_id',
              'saved_address_kind', 'buyer_is_separate', 'notify_is_same',
              'consignee_emails', 'consignee_phones', 'consignee_gst_number',
              'consignee_pic', 'consignee_address', *TEXT_FIELDS}
    if not isinstance(data, dict) or set(data) - fields:
        raise ValueError('Invalid delivery fields.')
    old = old or {}
    if any(key in data for key in TEXT_FIELDS) or (
            any(key in old for key in TEXT_FIELDS)
            and not set(data) - {'instructions'}):
        if set(data) - {*TEXT_FIELDS, 'instructions', 'buyer_is_separate',
                        'notify_is_same', 'consignee_emails', 'consignee_phones',
                        'consignee_gst_number', 'consignee_pic', 'consignee_address'}:
            raise ValueError('Use party text blocks or structured delivery fields, not both.')
        return text_delivery(data, old, destination, draft)
    saved_id = data.get('saved_address_id', old.get('saved_address_id'))
    kind = data.get('saved_address_kind', old.get('saved_address_kind'))
    if 'shipping_address' in data:
        if data.get('saved_address_id') is not None:
            raise ValueError('Choose a saved address or a custom address.')
        saved_id, kind = None, None
    if saved_id is not None:
        if (type(saved_id) is not int
                or not 1 <= saved_id <= 9223372036854775807
                or kind not in ('billing', 'shipping')):
            raise ValueError('Choose a valid saved address version.')
        saved = connection.execute(
            'SELECT * FROM client_address_history WHERE id = ? '
            'AND client_id = ?', (saved_id, client['id']),
        ).fetchone()
        if not saved:
            raise ValueError('Saved address does not belong to this client.')
        shipping = json.loads(saved[kind + '_address_json'])
    else:
        if kind is not None:
            raise ValueError('Address kind requires a saved address version.')
        shipping = data.get('shipping_address',
                            old.get('shipping_address', {}))
    result = {
        'shipping_address': address(shipping),
        'billing_address': address(data.get('billing_address', old.get(
            'billing_address', json.loads(client['billing_address_json'])))),
        'instructions': text(data.get('instructions', old.get(
            'instructions', '')), 2000, 'delivery instructions'),
    }
    if not result['shipping_address'] and not draft:
        raise ValueError('Shipping address requires street and country.')
    for key in ('consignee', 'buyer', 'notify_party'):
        result[key] = party(data.get(key, old.get(key, {})),
                            key == 'consignee' and not draft)
    return result, saved_id, kind


def save_delivery(connection, order_id, values, actor):
    """Append a delivery version; never update client defaults/history."""
    snapshot, saved_id, kind = values
    connection.execute(
        'INSERT INTO order_delivery_versions '
        '(order_id, snapshot_json, saved_address_id, saved_address_kind, '
        'recorded_by) VALUES (?, ?, ?, ?, ?)',
        (order_id, json.dumps(snapshot), saved_id, kind, actor),
    )


def delivery_version(row):
    """Decode provenance together with the immutable address snapshot."""
    result = dict(row)
    result.update(json.loads(result.pop('snapshot_json')))
    return result


def details(connection, order):
    """Calculate totals and return independent line and delivery versions."""
    from backend.settings import shared_hsn
    hsn = shared_hsn(connection)
    discount_snapshot = json.loads(order['discount_json'] or 'null')
    lines = []
    from backend.common.currencies import configured_rates
    discount_rates = {'USD': Decimal('1'), **{
        code: Decimal(str(rate)) for code, rate in configured_rates(connection).items()
        if rate is not None}}
    totals = {}
    for row in connection.execute(
            'SELECT * FROM order_sku_lines WHERE order_id = ? '
            'AND is_active = 1 ORDER BY id', (order['id'],)):
        line = serialize(row)
        discount_base = Decimal(line.get('catalog_original_price') or line['unit_price'])
        if line['currency'] != order['currency']:
            source_rate = discount_rates.get(line['currency'])
            target_rate = discount_rates.get(order['currency'])
            line['discount_base_price'] = (format(
                (discount_base / source_rate * target_rate).quantize(Decimal('.01'), rounding=ROUND_HALF_UP), '.2f')
                if source_rate and target_rate else None)
        else:
            line['discount_base_price'] = format(discount_base, '.2f')
        if hsn:
            line['hsn_code'] = hsn
        source = line.pop('source_snapshot_json')
        line['source_snapshot'] = json.loads(source) if source else None
        lines.append(line)
        code = line['currency']
        subtotal_price = line['unit_price']
        uses_original = (discount_snapshot and
                         (discount_snapshot.get('scope') in ('all', 'total')
                          or line['id'] in discount_snapshot.get('line_ids', [])))
        if uses_original and line.get('catalog_original_price') is not None:
            subtotal_price = line['catalog_original_price']
        subtotal = (Decimal(subtotal_price) * Decimal(line['quantity'])).quantize(
            Decimal('0.01'))
        totals[code] = totals.get(code, Decimal(0)) + subtotal
    versions = [delivery_version(row) for row in connection.execute(
        'SELECT * FROM order_delivery_versions WHERE order_id = ? '
        'ORDER BY id DESC', (order['id'],),
    )]
    result = dict(order)
    result['discount'] = json.loads(result.pop('discount_json', None) or 'null')
    result['shipping_charges'] = format(Decimal(result['shipping_minor']) / 100, '.2f')
    result['bank_charges'] = format(Decimal(result['bank_charges_minor']) / 100, '.2f')
    invoices = [dict(row) for row in connection.execute(
        'SELECT id, reference, currency, created_at, workbook_format, '
        '(pdf IS NOT NULL) AS has_pdf FROM order_invoices '
        'WHERE order_id = ? AND deleted_at IS NULL ORDER BY id DESC', (order['id'],))]
    for invoice in invoices:
        invoice['versions'] = [dict(row) for row in connection.execute(
            'SELECT id AS version_id,version_no,currency,created_at,workbook_format,'
            '(pdf IS NOT NULL) AS has_pdf FROM order_invoice_versions '
            'WHERE invoice_id=? ORDER BY version_no', (invoice['id'],))]
        if not invoice['versions']:
            invoice['versions'] = [{
                'version_id': None, 'version_no': 1, 'currency': invoice['currency'],
                'created_at': invoice['created_at'], 'workbook_format': invoice['workbook_format'],
                'has_pdf': invoice['has_pdf'],
            }]
    legacy_review = []
    if order['reference'] == 'LEGACY-ENQ-' + str(order['enquiry_id']):
        legacy_review = [serialize(row) for row in connection.execute(
            'SELECT s.* FROM enquiry_sku_lines s WHERE s.enquiry_id = ? '
            'AND s.is_active = 1 AND s.quantity_milli % 1000 != 0 '
            'AND NOT EXISTS (SELECT 1 FROM order_legacy_line_reviews r '
            'JOIN order_sku_lines replacement ON replacement.id = r.replacement_line_id '
            'WHERE r.order_id = ? AND r.source_line_id = s.id '
            'AND replacement.order_id = ? AND replacement.is_active = 1)',
            (order['enquiry_id'], order['id'], order['id']))]
    return {'order': result, 'lines': lines, 'invoices': invoices, 'shared_hsn_code': hsn,
            'pi_line_requirements': pi_line_requirements(lines),
            'legacy_lines_requiring_review': legacy_review,
            'subtotals': {key: format(value, '.2f')
                          for key, value in totals.items()},
            'delivery': versions[0] if versions else None,
            'delivery_history': versions}


def record_revision(connection, order_id, user, action):
    """Record complete order state in the same transaction as each write."""
    state = details(connection, read_order(connection, user, order_id))
    # Delivery history has its own immutable table; copy the current version.
    state.pop('delivery_history')
    connection.execute(
        'INSERT INTO order_revisions '
        '(order_id, action, snapshot_json, actor_user_id) VALUES (?, ?, ?, ?)',
        (order_id, action, json.dumps(state), user['id']),
    )


def copied_line(connection, user, enquiry_id, line_id):
    """Copy only an active line from this order's authorized enquiry."""
    if (type(line_id) is not int or not 1 <= line_id <= 9223372036854775807
            or not read_enquiry(connection, user, enquiry_id)):
        raise ValueError('Invalid source enquiry line.')
    source = connection.execute(
        'SELECT * FROM enquiry_sku_lines WHERE id = ? AND enquiry_id = ? '
        'AND is_active = 1', (line_id, enquiry_id),
    ).fetchone()
    if not source:
        raise ValueError('Choose an active line belonging to this enquiry.')
    snapshot = serialize(source)
    values = validate_line({key: snapshot[key] for key in (
        'sku', 'description', 'quantity', 'unit_price', 'currency')})
    values.update(source_enquiry_line_id=line_id,
                  source_snapshot_json=json.dumps(snapshot))
    return values


def insert_lines(connection, order_id, lines, actor):
    """Persist new stable IDs with optional source traceability."""
    count = connection.execute(
        'SELECT COUNT(*) FROM order_sku_lines WHERE order_id = ? '
        'AND is_active = 1', (order_id,),
    ).fetchone()[0]
    if not lines or count + len(lines) > 50:
        raise ValueError('An order supports 1 to 50 active SKU lines.')
    existing_skus = {row['sku'].strip().lower() for row in connection.execute(
        'SELECT sku FROM order_sku_lines WHERE order_id=? AND is_active=1', (order_id,))}
    for line in lines:
        key = line['sku'].strip().lower()
        if key in existing_skus:
            raise ValueError(f"SKU {line['sku']} is already in the draft. "
                             'Increase the quantity of the existing draft item instead.')
        existing_skus.add(key)
    checked_lines = [line for line in lines if not line.get('manual_entry')]
    if checked_lines:
        from backend.orders.catalog import validate_stock_batch
        products=validate_stock_batch(((line['sku'], Decimal(line['quantity_milli'])/1000)
                              for line in checked_lines), connection)
        from flask import has_request_context
        if has_request_context():
            from backend.common.auth import get_current_user
            from backend.orders.policy import can_edit_catalog,check_reduction
            from backend.common.currencies import configured_rates
            from backend.settings import shared_hsn
            from decimal import ROUND_HALF_UP
            rates={'USD':Decimal(1),**configured_rates(connection)}
            for line in checked_lines:
                product=(products or {}).get(line['sku'].strip().casefold())
                if not product:
                    raise ValueError('Catalog details could not be verified. Retry the SKU lookup.')
                if product.get('price') is None and product.get('sale_price') is None:
                    # Some external catalogs return useful SKU details without
                    # pricing. Keep those details and the user's entered price.
                    expected={'description':str(product.get('title') or '').strip(),
                              'hsn_code':shared_hsn(connection) or ''}
                    for key,value in expected.items():line.setdefault(key,value)
                    line.setdefault('item_condition',canonical_item_condition(product.get('condition')))
                    if not can_edit_catalog(get_current_user()) and any(
                            line[key]!=value for key,value in expected.items()):
                        raise ValueError('Lookup SKU details are fixed. Retry lookup to use current catalog details.')
                    line['catalog_original_price_minor']=None
                    line['catalog_sale_price_minor']=None
                    line['policy_price_minor']=line['unit_price_minor']
                    line['policy_currency']=line['currency']
                    continue
                factor=rates.get(line['currency'])
                if not factor and line['currency']=='INR':
                    from backend.quotation_tool.shopify import get_inr_rate
                    factor=get_inr_rate()
                if not factor:
                    raise ValueError('Configure current exchange rates for this SKU currency.')
                def minor(value):
                    try:
                        amount=Decimal(str(value))*Decimal(str(factor))
                        if not amount.is_finite() or not 0<=amount<=Decimal('999999999.99'):raise ValueError('Unsupported catalog price.')
                        return int((amount*100).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
                    except ArithmeticError as error:raise ValueError('Unsupported catalog price.') from error
                original=minor(product['price'] if product.get('price') is not None else product['sale_price'])
                sale=minor(product['sale_price']) if product.get('sale_price') is not None else None
                agreed=sale if sale is not None else original
                check_reduction(Decimal(agreed)/100,Decimal(line['unit_price_minor'])/100,sku=line['sku'],connection=connection)
                expected={'description':str(product.get('title') or '').strip(),
                          'unit_price_minor':agreed,
                          'hsn_code':shared_hsn(connection) or ''}
                for key,value in expected.items():line.setdefault(key,value)
                line.setdefault('item_condition',canonical_item_condition(product.get('condition')))
                if not can_edit_catalog(get_current_user()) and any(line[key]!=value for key,value in expected.items()):
                    raise ValueError('Lookup SKU details are fixed. Retry lookup to use current catalog details.')
                line['catalog_original_price_minor']=original
                line['catalog_sale_price_minor']=sale
                line['policy_price_minor']=agreed
                line['policy_currency']=line['currency']
    for line in lines:
        line.setdefault('policy_price_minor',line['unit_price_minor'])
        line.setdefault('policy_currency',line['currency'])
        columns = ', '.join(line)
        marks = ', '.join('?' for _ in line)
        connection.execute(
            'INSERT INTO order_sku_lines (' + columns
            + ', order_id, created_by, updated_by) VALUES (' + marks
            + ', ?, ?, ?)', [*line.values(), order_id, actor, actor],
        )


def validate_order_pricing(connection, order_id, user):
    from backend.orders.invoices import calculate
    from backend.common.currencies import configured_rates
    state=details(connection,read_order(connection,user,order_id))
    if not state['lines']:return
    currency=state['order']['currency']
    rates={'USD':'1',**configured_rates(connection)} if any(line['currency']!=currency for line in state['lines']) else None
    calculate(state,currency,rates,Decimal(0))
