"""Validated editable PI snapshots, independent of a reference workbook."""
import base64
import json
import re
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from backend.config import ROOT_DIR
from backend.client_leads.details import text,phone
from backend.enquiries.lines import number, serialize
from backend.orders.company import get_profile
from backend.orders.parties import text_delivery, parse_block, LABELS
from backend.orders.locations import country_block, gst_number, with_gst, without_gst, address_only, COPIED_CONTACT, CALLING_CODES, COUNTRIES
from backend.orders.service import header, order_line
from backend.common.currencies import CURRENCIES, conversion_rates, configured_rates

ASSETS = ('header.png', 'payment_options.jpg', 'signature.png')
ORDER_FIELDS = {'po_reference', 'pi_reference', 'payment_terms', 'delivery_terms', 'destination',
                'delivery_time', 'dispatch_method', 'notes'}
LINE_FIELDS = {'id','sku','description','hsn_code','item_condition','uom','quantity','unit_price'}


def company_phone(company):
    if company.get('prepared_phone'):
        return phone(company['prepared_phone'])
    for line in company.get('seller',[]):
        match=re.match(r'^\s*(?:Tel|Telephone|Phone)\s*:?\s*(.+)',line,re.I)
        if match:
            try:return phone(match[1].split('/')[0].strip())
            except ValueError:continue
    return ''


def party_block(party, address):
    party = party or {}
    address = address or {}
    return '\n'.join(filter(None, [party.get('name'), *[address.get(key) for key in
        ('line1','line2','city','state','postal_code')],
        'Country: '+address['country'] if address.get('country') else '',
        *[label+party[key] for key,label in (('phone','Tel/Phone: '),('pic','PIC: '),
          ('email','Email: '),('gst_number','GST: ')) if party.get(key)]]))


def apply_client_phone_format(value, formatted_phone):
    """Restore client phone formatting in older saved orders when digits match."""
    if not formatted_phone:
        return value
    pattern = re.compile(r'^(\s*(?:Tel(?:/Phone)?|Telephone|Phone)\s*:\s*)(.*)$', re.I | re.M)
    digits = lambda phone_value: re.sub(r'\D', '', phone_value)
    for line in value.splitlines():
        match = pattern.match(line)
        if match and digits(match[2]) == digits(formatted_phone):
            return pattern.sub(lambda found: found[1] + formatted_phone, value, count=1)
    return value


def restore_consignee_contacts(value, client):
    """Recover client contacts from older orders that stored them as address text."""
    lines = value.splitlines()
    bare_phones = []
    kept = []
    for line in lines:
        if re.fullmatch(r'\s*\+?[0-9][0-9 ()-]{6,}\s*', line):
            bare_phones.append(line.strip())
        else:
            kept.append(line)
    emails = [client.get('email', ''), *client.get('emails', [])]
    phones = []
    code, number = client.get('phone_country_code', ''), client.get('phone_number', '')
    if number:
        phones.append(' '.join(part for part in (code, number) if part))
    phones.extend((code + ' ' + item if code and not item.strip().startswith('+') else item)
                  for item in client.get('phones', []))
    phones.extend(bare_phones)
    emails = list(dict.fromkeys(item.strip() for item in emails if isinstance(item, str) and item.strip()))
    phones = list({re.sub(r'\D', '', item.strip()): item.strip() for item in phones
                   if isinstance(item, str) and item.strip()}.values())
    has_email = any(re.match(r'^\s*E-?mail\s*:\s*(?!\*required\s*$).+', line, re.I) for line in kept)
    has_phone = any(re.match(r'^\s*(?:Tel(?:/Phone)?|Telephone|Phone)\s*:\s*.*\d{7,}', line, re.I) for line in kept)
    phone_index = next((index for index, line in enumerate(kept)
                        if re.match(r'^\s*(?:Tel(?:/Phone)?|Telephone|Phone)\s*:', line, re.I)), None)
    if phone_index is not None and bare_phones:
        existing = re.sub(r'^\s*(?:Tel(?:/Phone)?|Telephone|Phone)\s*:\s*', '', kept[phone_index], flags=re.I)
        merged = [item.strip() for item in existing.split(',') if item.strip() and '*required' not in item]
        merged.extend(bare_phones)
        merged = list({re.sub(r'\D', '', item): item for item in merged}.values())
        kept[phone_index] = 'Tel/Phone: ' + ', '.join(merged)
        has_phone = bool(merged)
    if not has_phone and phones:
        kept = [line for line in kept if not re.match(r'^\s*(?:Tel(?:/Phone)?|Telephone|Phone)\s*:', line, re.I)]
        kept.append('Tel/Phone: ' + ', '.join(phones))
    if not has_email and emails:
        kept = [line for line in kept if not re.match(r'^\s*E-?mail\s*:', line, re.I)]
        kept.append('Email: ' + ', '.join(emails))
    return '\n'.join(kept)


def required_consignee_contacts(value, country=''):
    """Keep missing contact prompts in the editable PI text itself."""
    india = country.strip().casefold() == 'india'
    lines = (value if india else without_gst(value)).splitlines()
    fields = [
        ('Tel/Phone', re.compile(r'^\s*(?:Tel(?:/Phone)?|Telephone|Phone)\s*:\s*(.*)$', re.I)),
        ('PIC', re.compile(r'^\s*PIC\s*:\s*(.*)$', re.I)),
        ('Email', re.compile(r'^\s*E-?mail\s*:\s*(.*)$', re.I)),
    ]
    if india:
        fields.insert(0, ('GST No.', re.compile(r'^\s*GST(?:IN|\s*(?:No\.?|Number))?\s*:\s*(.*)$', re.I)))
    for label, pattern in fields:
        index = next((i for i, line in enumerate(lines) if pattern.match(line)), None)
        original = pattern.match(lines[index])[1].strip() if index is not None else ''
        raw = original.replace('*required', '').strip()
        if label == 'Tel/Phone' and not raw:
            raw = CALLING_CODES.get(country.strip().upper(), '')
        missing = not raw or (label == 'Tel/Phone' and len(re.sub(r'\D', '', raw)) < 7)
        display = label + ': ' + (raw + ' ' if label == 'Tel/Phone' and raw else '') + '*required' if missing else label + ': ' + raw
        if index is not None:
            if missing or '*required' in original: lines[index] = display
            continue
        if label == 'GST No.':
            position = next((i for i, line in enumerate(lines) if re.match(
                r'^\s*(?:Tel(?:/Phone)?|Telephone|Phone|PIC|E-?mail)\s*:', line, re.I)), len(lines))
        elif label == 'Tel/Phone':
            position = next((i for i, line in enumerate(lines) if re.match(r'^\s*(?:PIC|E-?mail)\s*:', line, re.I)), len(lines))
        elif label == 'PIC':
            position = next((i for i, line in enumerate(lines) if re.match(r'^\s*E-?mail\s*:', line, re.I)), len(lines))
        else:
            position = len(lines)
        lines.insert(position, display)
    patterns = [re.compile(r'^\s*GST(?:IN|\s*(?:No\.?|Number))?\s*:', re.I),
                re.compile(r'^\s*(?:Tel(?:/Phone)?|Telephone|Phone)\s*:', re.I),
                re.compile(r'^\s*PIC\s*:', re.I),
                re.compile(r'^\s*E-?mail\s*:', re.I)]
    contacts = []
    for pattern in patterns:
        index = next((i for i, line in enumerate(lines) if pattern.match(line)), None)
        if index is not None:
            contacts.append(lines[index])
    lines = [line for line in lines if not any(pattern.match(line) for pattern in patterns)]
    country_index = next((i for i, line in enumerate(lines) if i and (
        re.match(r'^\s*Country\s*:', line, re.I) or line.strip().upper() in COUNTRIES)), None)
    position = country_index + 1 if country_index is not None else len(lines)
    lines[position:position] = contacts
    return '\n'.join(lines)


def without_repeated_consignee_name(value):
    """Remove a recipient name mistakenly repeated as the first address line."""
    lines = value.splitlines()
    if not lines:
        return value
    first = lines[0].strip().casefold()
    index = 1
    while index < len(lines) and not lines[index].strip():
        index += 1
    if first and index < len(lines) and lines[index].strip().casefold() == first:
        del lines[index]
    return '\n'.join(lines)


def sync_locations(doc):
    """The selected order country owns both highlighted PI locations."""
    source_delivery = doc['source_state'].get('delivery') or {}
    country = doc['order']['destination'].strip().upper()
    if not country:
        explicit = re.search(r'^\s*Country\s*:\s*(.+)$',doc['delivery']['consignee_text'],re.I|re.M)
        country = (explicit[1].strip() if explicit else
            (source_delivery.get('shipping_address') or {}).get('country','')).upper()
    if not country and doc['currency'] == 'INR':
        country = 'INDIA'
    previous = [(source_delivery.get('shipping_address') or {}).get('country'),
                doc['source_state']['order'].get('destination')]
    doc['delivery']['consignee_text'] = re.sub(r'^(\s*)(?:Tel|Telephone|Phone)\s*:', r'\1Tel/Phone:',
        country_block(without_repeated_consignee_name(doc['delivery']['consignee_text']), country, previous), flags=re.I|re.M)
    buyer=doc['delivery'].get('buyer_text','')
    buyer_is_separate=doc['delivery'].get('buyer_is_separate')
    if buyer_is_separate is None:
        buyer_lines='\n'.join(line.strip() for line in buyer.splitlines() if line.strip())
        consignee_lines='\n'.join(line.strip() for line in address_only(doc['delivery']['consignee_text'], country).splitlines() if line.strip())
        buyer_is_separate=buyer_lines.casefold()!=consignee_lines.casefold()
    doc['delivery']['buyer_is_separate']=buyer_is_separate
    consignee_gst=gst_number(doc['delivery']['consignee_text']) if country == 'INDIA' else ''
    buyer_gst=gst_number(buyer) if country == 'INDIA' else ''
    if country == 'INDIA':
        doc['delivery']['consignee_text']=required_consignee_contacts(
            with_gst(doc['delivery']['consignee_text'],consignee_gst or buyer_gst or '*required'), country)
        doc['delivery']['buyer_text']=without_gst(buyer)
    else:
        doc['delivery']['consignee_text']=required_consignee_contacts(
            with_gst(doc['delivery']['consignee_text'],consignee_gst), country)
    doc['order']['destination'] = country
    gst = gst_number(doc['delivery']['consignee_text'])
    doc['consignee_gst_number'] = '' if country != 'INDIA' or gst == '*required' else gst
    doc['delivery']['notify_text']=without_gst(doc['delivery']['notify_text'])
    if country!='INDIA':doc['delivery']['buyer_text']=without_gst(doc['delivery']['buyer_text'])
    return doc


def prepare(state, user, currency, rate, bulk_description=None):
    from backend.orders.invoices import calculate
    from backend.database import get_db
    connection = get_db()
    try:
        company = get_profile(connection)
        configured_inr = configured_rates(connection).get('INR')
        account = connection.execute(
            'SELECT phone_country_code, phone_number FROM users WHERE id = ?',
            (user['id'],),
        ).fetchone()
        prepared_phone = phone(account['phone_country_code'] + account['phone_number']) if account and account['phone_number'] else ''
        client_phone_row = connection.execute(
            'SELECT phone_country_code, phone_number, email, emails_json, phones_json '
            'FROM client_leads WHERE id = ?',
            (state['order'].get('client_id'),),
        ).fetchone() if state['order'].get('client_id') else None
        client_contacts = ({**dict(client_phone_row),
            'emails': json.loads(client_phone_row['emails_json'] or '[]'),
            'phones': json.loads(client_phone_row['phones_json'] or '[]')}
            if client_phone_row else {})
        client_phone = (' '.join(part for part in (
            client_phone_row['phone_country_code'], client_phone_row['phone_number']) if part)
            if client_phone_row else '')
    finally:
        connection.close()
    if currency not in CURRENCIES:
        raise ValueError('Choose USD, INR, AED, GBP, EUR or SGD PI currency.')
    reference = text(state['order']['pi_reference'],100,'Proforma Invoice No.')
    if not reference:
        raise ValueError('Enter the Proforma Invoice No. in order details before opening a PI preview.')
    tax = Decimal(company['tax_rates'][currency])
    if not tax.is_finite() or not 0 <= tax <= 1:
        raise ValueError('Company PI tax configuration is invalid.')
    sources = {state['order']['currency'], *[line['currency'] for line in state['lines']]}
    if any(code != currency for code in sources) and not (sources | {currency}).issubset({'USD','INR'}):
        rate = conversion_rates(sources | {currency})
    if rate is None and any(code!=currency for code in sources):
        from backend.quotation_tool.shopify import get_inr_rate
        quoted_rate=configured_inr or get_inr_rate()
        if quoted_rate is None:raise ValueError('The quotation exchange rate is unavailable. Try again shortly.')
        try:rate=format(Decimal(str(quoted_rate)).quantize(Decimal('0.000001')),'.6f')
        except Exception as error:raise ValueError('The quotation exchange rate is unavailable. Try again shortly.') from error
    totals = calculate(state,currency,rate,tax)
    order = deepcopy(state['order'])
    order['delivery_terms'] = order.get('delivery_terms') if order.get('delivery_terms') in ('DAP', 'EXW') else 'DAP'
    order['payment_terms'] = order['payment_terms'] or company['payment_terms'][currency]
    destination = state['delivery'] or {}
    consignee = destination.get('consignee_text',party_block(destination.get('consignee'),destination.get('shipping_address')))
    if isinstance(destination.get('consignee_address'), str):
        details = [line for line in consignee.splitlines() if (
            re.match(r'^\s*(?:Country\s*:|Tel(?:/Phone)?\s*:|Telephone\s*:|Phone\s*:|E-?mail\s*:|GST(?:IN|\s*(?:No\.?|Number))?\s*:|PIC\s*:)', line, re.I)
            or line.strip().upper() in COUNTRIES)]
        consignee = '\n'.join([destination['consignee_address'], *details])
    if any(key in destination for key in ('consignee_emails', 'consignee_phones',
                                         'consignee_gst_number', 'consignee_pic')):
        lines = [line for line in consignee.splitlines()
                 if not re.match(r'^\s*(?:Tel(?:/Phone)?|Telephone|Phone|E-?mail|GST(?:IN|\s*(?:No\.?|Number))?|PIC)\s*:', line, re.I)]
        phones = destination.get('consignee_phones') or []
        emails = destination.get('consignee_emails') or []
        gst = destination.get('consignee_gst_number') or ''
        pic = destination.get('consignee_pic') or ''
        if gst: lines.append('GST No.: ' + gst)
        if pic: lines.append('PIC: ' + pic)
        if phones: lines.append('Tel/Phone: ' + ', '.join(phones))
        if emails: lines.append('Email: ' + ', '.join(emails))
        consignee = '\n'.join(lines)
    consignee = restore_consignee_contacts(consignee, client_contacts)
    consignee = apply_client_phone_format(consignee, client_phone)
    buyer = destination.get('buyer_text') or party_block(destination.get('buyer'),destination.get('billing_address')) or consignee
    notify = destination.get('notify_text') or party_block(destination.get('notify_party'),destination.get('notify_party',{}).get('address')) or consignee
    if not destination.get('buyer_is_separate'):
        buyer = '(Same as consignee)'
    destination_country = str(order.get('destination', '')).strip()
    if destination.get('notify_is_same') or address_only(notify, destination_country).strip().casefold() == address_only(consignee, destination_country).strip().casefold():
        notify = '(Same as consignee)'
    assets = {}
    for name in ASSETS:
        path = ROOT_DIR/'assets'/'PI-img'/name
        try:
            assets[name] = base64.b64encode(path.read_bytes()).decode('ascii')
        except OSError as error:
            raise ValueError('Company PI image is missing: '+name) from error
    bulk = len(totals['lines']) > 4
    description = text(bulk_description or '', 2000, 'first-page description')
    if bulk and not description:
        raise ValueError('Enter the first-page description for this bulk PI. The products will be listed in Annexure-1.')
    return sync_locations({'schema_version':2,'reference':reference,
        'pi_format':'bulk' if bulk else 'normal', 'bulk_description':description if bulk else '',
        'date':datetime.now(timezone(timedelta(hours=5,minutes=30))).date().isoformat(),
        'prepared_by':user['username'],'prepared_phone':prepared_phone,'currency':currency,'order':order,
        'delivery':{'consignee_text':consignee,'buyer_text':buyer,'buyer_is_separate':destination.get('buyer_is_separate'), 'notify_text':notify,
                    'notify_is_same':destination.get('notify_is_same'),
                    'consignee_emails':destination.get('consignee_emails',[]),'consignee_phones':destination.get('consignee_phones',[]),
                    'consignee_gst_number':destination.get('consignee_gst_number',''),'consignee_pic':destination.get('consignee_pic',''),
                    'consignee_address':destination.get('consignee_address',''),
                    'instructions':destination.get('instructions','')},
        'totals':totals,'source_conversion':deepcopy(totals),'shared_hsn_code':state.get('shared_hsn_code',''),
        'source_state':state,'company':company,'assets':assets,
        'source_updated_at':state['order']['updated_at']})


def edit(document, edits, *, allow_pi_reference=False):
    from backend.orders.invoices import calculate
    if not isinstance(edits,dict) or set(edits)-{'date','prepared_phone','order','delivery','lines','shipping_charges','bank_charges','terms','amount_in_words','consignee_gst_number','bulk_description','annexure_quantity'}:
        raise ValueError('Invalid PI preview fields. Company details and invoice identity cannot be edited.')
    doc = deepcopy(document)
    if 'annexure_quantity' in edits:
        if doc.get('pi_format') != 'bulk':
            raise ValueError('Total annexure quantity is only available for bulk PIs.')
        doc['annexure_quantity'] = text(edits['annexure_quantity'],200,'total annexure quantity')
    if 'bulk_description' in edits:
        if doc.get('pi_format') != 'bulk':
            raise ValueError('A first-page summary description is only available for bulk PIs.')
        doc['bulk_description'] = text(edits['bulk_description'],2000,'first-page description')
    if 'terms' in edits:
        doc['terms'] = text(edits['terms'],20000,'terms and conditions')
    if 'amount_in_words' in edits:
        words = text(edits['amount_in_words'],2000,'amount in words')
        if words:doc['amount_in_words'] = words
        else:doc.pop('amount_in_words',None)
    if 'prepared_phone' in edits:
        doc['prepared_phone']=phone(edits['prepared_phone'])
    if 'date' in edits:
        raw = text(edits['date'],10,'PI date')
        try:
            if date.fromisoformat(raw).isoformat() != raw:
                raise ValueError()
        except ValueError as error:
            raise ValueError('PI date must use YYYY-MM-DD.') from error
        doc['date'] = raw
    if 'order' in edits:
        if not isinstance(edits['order'],dict) or set(edits['order'])-ORDER_FIELDS:
            raise ValueError('Invalid PI commercial fields.')
        validated = header(edits['order'],doc['order'])
        if validated['pi_reference'] != doc['order']['pi_reference'] and not allow_pi_reference:
            raise ValueError('The PI number is assigned from the database when you generate PDF or Excel.')
        for key in ORDER_FIELDS:
            doc['order'][key] = validated[key]
        if not doc['order']['pi_reference']:
            raise ValueError('Enter the Proforma Invoice No.')
        doc['reference'] = doc['order']['pi_reference']
    if 'delivery' in edits:
        if not isinstance(edits['delivery'],dict) or set(edits['delivery'])-{
                'consignee_text','buyer_text','notify_text','instructions','notify_is_same','consignee_emails','consignee_phones',
                'consignee_gst_number','consignee_pic','consignee_address'}:
            raise ValueError('Invalid PI party fields.')
        snapshot,_,_ = text_delivery(edits['delivery'],doc['delivery'],doc['order']['destination'],True)
        doc['delivery'] = {key:snapshot[key] for key in ('consignee_text','buyer_text','buyer_is_separate','notify_text','notify_is_same','consignee_emails','consignee_phones','consignee_gst_number','consignee_pic','consignee_address','instructions')}
    if 'consignee_gst_number' in edits:
        number_value = text(edits['consignee_gst_number'],200,'consignee GST number')
        doc['delivery']['consignee_text'] = with_gst(doc['delivery']['consignee_text'], number_value)
    lines = doc['totals']['lines']
    if 'lines' in edits:
        values = edits['lines']
        if not isinstance(values,list) or len(values)!=len(lines):
            raise ValueError('Keep the original order lines in the PI preview.')
        originals = {line['id']:line for line in lines}
        result,seen = [],set()
        for line in values:
            if (not isinstance(line,dict) or set(line)!=LINE_FIELDS or type(line['id']) is not int
                    or line['id'] not in originals or line['id'] in seen):
                raise ValueError('Invalid or duplicate preview item.')
            seen.add(line['id'])
            validated = order_line({**{k:v for k,v in line.items() if k!='id'},'currency':doc['currency']})
            if doc.get('shared_hsn_code'):
                validated['hsn_code'] = doc['shared_hsn_code']
            result.append({**originals[line['id']],**{k:v for k,v in serialize(validated).items() if k not in ('catalog_original_price','catalog_sale_price')},'manual_entry':originals[line['id']].get('manual_entry',0),'id':line['id']})
        lines = result
    shipping = edits.get('shipping_charges',doc['totals']['shipping'])
    shipping_minor = number(shipping,2,Decimal('999999999.99'))
    bank = edits.get('bank_charges',doc['totals'].get('bank_charges', '0.00'))
    bank_minor = number(bank,2,Decimal('999999999.99'))
    # Editable prices are already in the explicitly selected PI currency. Never
    # convert an edited displayed rate a second time.
    state = {'order':{**doc['order'],'currency':doc['currency'],
                      'shipping_charges':format(Decimal(shipping_minor)/100,'.2f'),
                      'bank_charges':format(Decimal(bank_minor)/100,'.2f')},
             'lines':[{**line,'currency':doc['currency']} for line in lines]}
    discount = state['order'].get('discount')
    if discount and discount['type'] in ('amount', 'unit_amount'):
        discount = deepcopy(discount)
        source = doc['source_state']['order']['currency']
        if source != doc['currency']:
            from backend.orders.invoices import money
            value = Decimal(discount['value'])
            rates = doc['source_conversion'].get('exchange_rates')
            if rates:
                converted = value / Decimal(rates[source]) * Decimal(rates[doc['currency']])
            else:
                rate = Decimal(doc['source_conversion']['usd_inr_rate'])
                converted = value * rate if source == 'USD' else value / rate
            discount['value'] = format(money(converted), '.2f')
        state['order']['discount'] = discount
    calculation_rate = None
    discount = state['order'].get('discount') or {}
    if discount.get('line_amounts'):
        amount_currency = discount.get('line_amounts_currency')
        if not amount_currency:
            selected_ids = set(discount.get('line_ids') or ())
            amount_currency = next((line.get('source_currency') or line['currency']
                                    for line in lines
                                    if discount['scope'] in ('all','total') or line['id'] in selected_ids),
                                   doc['currency'])
        if amount_currency != doc['currency']:
            needed = {amount_currency,doc['currency']}
            saved_rates = doc.get('source_conversion',{}).get('exchange_rates') or {}
            if needed.issubset(saved_rates):
                calculation_rate = saved_rates
            elif needed.issubset({'USD','INR'}) and doc.get('source_conversion',{}).get('usd_inr_rate'):
                calculation_rate = Decimal(doc['source_conversion']['usd_inr_rate'])
            else:
                calculation_rate = conversion_rates(needed)
    doc['totals'] = calculate(state,doc['currency'],calculation_rate,Decimal(doc['totals']['tax_rate']))
    return sync_locations(doc)


def recalculate(document, edits):
    """Calculate numeric edits independently of incomplete party/commercial text."""
    if not isinstance(edits,dict) or set(edits)-{'lines','shipping_charges','bank_charges'}:
        raise ValueError('Provide item prices, quantities and shipping charges.')
    numeric={}
    if 'lines' in edits:
        if not isinstance(edits['lines'],list):raise ValueError('Provide item lines.')
        originals={line['id']:line for line in document['totals']['lines']}
        values=[]
        for line in edits['lines']:
            if not isinstance(line,dict) or type(line.get('id')) is not int or line['id'] not in originals:
                raise ValueError('Invalid preview item.')
            original=originals[line['id']]
            values.append({key:line.get(key,original[key]) if key in ('quantity','unit_price','uom') else original[key] for key in LINE_FIELDS})
        numeric['lines']=values
    if 'shipping_charges' in edits:numeric['shipping_charges']=edits['shipping_charges']
    if 'bank_charges' in edits:numeric['bank_charges']=edits['bank_charges']
    return edit(document,numeric)


def print_document(document, edits, *, allow_pi_reference=False):
    """Render in-progress text without saving or applying issuance validation."""
    doc = deepcopy(document)
    if 'annexure_quantity' in edits:
        doc['annexure_quantity'] = text(edits['annexure_quantity'],200,'total annexure quantity')
    # Calculate valid numeric changes independently of unfinished contact text.
    numeric = {}
    if isinstance(edits.get('lines'),list):
        originals = {line['id']:line for line in doc['totals']['lines']}
        numeric['lines'] = []
        for line in edits['lines']:
            if not isinstance(line,dict) or type(line.get('id')) is not int or line['id'] not in originals:
                continue
            original = originals[line['id']]
            numeric['lines'].append({key:line.get(key,original[key]) if key in ('quantity','unit_price') else original[key]
                for key in LINE_FIELDS})
    if 'shipping_charges' in edits:numeric['shipping_charges']=edits['shipping_charges']
    if 'bank_charges' in edits:numeric['bank_charges']=edits['bank_charges']
    try:
        doc = edit(doc,numeric)
    except ValueError as error:
        from backend.orders.policy import DiscountLimitError
        if isinstance(error,DiscountLimitError):raise
        # Unfinished numeric inputs can still be printed using the last totals.
        pass
    for key in ('date','prepared_phone','terms','bulk_description','amount_in_words'):
        if isinstance(edits.get(key),str):doc[key]=edits[key][:20000]
    if isinstance(edits.get('order'),dict):
        if (edits['order'].get('pi_reference',doc['order']['pi_reference']) != doc['order']['pi_reference']
                and not allow_pi_reference):
            raise ValueError('The PI number is assigned from the database when you generate PDF or Excel.')
        for key in ORDER_FIELDS:
            if isinstance(edits['order'].get(key),str):doc['order'][key]=edits['order'][key][:5000]
        doc['reference']=doc['order']['pi_reference']
    if isinstance(edits.get('delivery'),dict):
        for key in ('consignee_text','buyer_text','notify_text','instructions'):
            if isinstance(edits['delivery'].get(key),str):doc['delivery'][key]=edits['delivery'][key][:20000]
    if isinstance(edits.get('consignee_gst_number'),str):
        doc['delivery']['consignee_text']=with_gst(doc['delivery']['consignee_text'],edits['consignee_gst_number'][:200])
    if isinstance(edits.get('lines'),list):
        changes={line.get('id'):line for line in edits['lines'] if isinstance(line,dict) and type(line.get('id')) is int}
        for line in doc['totals']['lines']:
            for key in ('description','hsn_code','item_condition','uom'):
                value=changes.get(line['id'],{}).get(key)
                if isinstance(value,str):line[key]=value[:20000]
    return sync_locations(doc)


class PiDetailsRequired(ValueError):
    def __init__(self, fields):
        self.missing_fields = fields
        super().__init__('Complete these details before generating or downloading the PI PDF:\n' + '\n'.join('• ' + field for field in fields))


class ExWorkCountryRequired(ValueError):
    code='exwork_india_required'

    def __init__(self):
        super().__init__('Ex-work is only valid when the destination country is INDIA. Set the destination to INDIA or change Delivery Terms to DAP before generating the PI PDF or Excel file.')


def missing_details(doc):
    missing = []
    reference = str(doc.get('reference', '')).strip()
    if not reference or reference.endswith('/'):
        missing.append('Proforma Invoice No. (complete prefix and number)')
    if not str(doc.get('order', {}).get('po_reference', '')).strip():
        missing.append('Purchase Order No.')
    country = str(doc.get('order', {}).get('destination', '')).strip()
    values = {}
    for line in doc.get('delivery', {}).get('consignee_text', '').splitlines()[1:]:
        match = re.fullmatch(r'\s*([^:]+):\s*(.*)', line)
        if match:
            key = LABELS.get(match[1].strip().lower())
            if key: values[key] = match[2].strip()
    if not (country or values.get('country')):
        missing.append('Consignee country')
    required = [('phone', 'Tel/Phone'), ('pic', 'PIC'), ('email', 'Email')]
    india = (country or values.get('country', '')).casefold() == 'india'
    buyer_text=doc.get('delivery',{}).get('buyer_text','')
    if india:
        gst=gst_number(doc.get('delivery',{}).get('consignee_text',''))
        if not gst or '*required' in gst:
            missing.append('Consignee GST No.')
    for key, label in required:
        if not values.get(key) or '*required' in values[key] or (key == 'phone' and len(re.sub(r'[^0-9]', '', values[key])) < 7):
            missing.append('Consignee ' + label)
    return missing


def validate_pdf_details(doc):
    if (doc.get('order',{}).get('delivery_terms')=='EXW' and
            str(doc.get('order',{}).get('destination','')).strip().upper()!='INDIA'):
        raise ExWorkCountryRequired()
    # Contact/GST omissions are advisory; invoice identity and country still
    # gate exports. Keep missing_details complete for editor warnings.
    missing = [field for field in missing_details(doc)
               if field not in ('Consignee GST No.', 'Buyer GST No.', 'Consignee Tel/Phone', 'Consignee PIC', 'Consignee Email')]
    if missing:
        raise PiDetailsRequired(missing)
    # A calling code alone is an unfinished phone value. Treat it as missing
    # while still validating other supplied contact details.
    consignee = re.sub(
        r'^\s*(?:Tel(?:/Phone)?|Telephone|Phone)\s*:\s*(\+?\d{1,6})\s*$',
        '', doc['delivery']['consignee_text'], flags=re.I|re.M)
    try:
        parse_block(consignee, doc['order'].get('destination', ''))
    except ValueError as error:
        raise ValueError('Consignee details: ' + str(error)) from error


def validate_ready(doc):
    if 'totals' in doc and not (doc.get('totals',{}).get('lines') or []):
        raise ValueError('Add at least one SKU to this order before generating a PI.')
    validate_pdf_details(doc)
    if doc.get('pi_format') == 'bulk':
        if not text(doc.get('bulk_description',''),2000,'first-page description'):
            raise ValueError('Enter the first-page description for this bulk PI.')
    if not str(doc.get('reference','')).strip():
        raise ValueError('Enter the Proforma Invoice No.')
    if not str(doc['order'].get('po_reference','')).strip():
        raise ValueError('Enter the Purchase Order No.')
