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
from backend.orders.contact_markers import strip_required, without_calling_code_only
from backend.orders.parties import text_delivery, parse_block, LABELS
from backend.orders.locations import country_block, gst_number, with_gst, without_gst, address_only, COPIED_CONTACT, CALLING_CODES, COUNTRIES
from backend.orders.service import (header, order_line, canonical_item_condition,
    ITEM_CONDITIONS, ITEM_UOMS)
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
    """Remove obsolete required markers from optional contact fields."""
    lines=[]
    for line in value.splitlines():
        if COPIED_CONTACT.match(line):
            line=line.replace('*required','').rstrip()
            if line.endswith(':') or line.endswith(':+') or re.search(r':\s*\+\d{1,3}\s*$',line):
                continue
        lines.append(line)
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


def normalize_conditions(doc):
    """Show older free-text conditions (such as 'used') as the matching list option."""
    for line in doc['totals']['lines']:
        line['item_condition'] = canonical_item_condition(line.get('item_condition')) or line.get('item_condition') or ''
    return doc


def validated_preview_line(line, original, currency):
    """Validate one edited line without rejecting untouched historical values.

    Older orders can hold a condition or unit that is no longer on the list.
    Such a value must not block a quantity change on that line. It is kept until
    the user picks a listed option; any newly entered value must be on the list.
    """
    values = {**{key:value for key,value in line.items() if key != 'id'}, 'currency':currency}
    values['item_condition'] = canonical_item_condition(values['item_condition']) or values['item_condition']
    kept = {}
    for key,allowed,placeholder in (('item_condition',ITEM_CONDITIONS,''),('uom',ITEM_UOMS,'PCs')):
        if values[key] and values[key] == original.get(key) and values[key] not in allowed:
            kept[key] = values[key]
            values[key] = placeholder
    return {**order_line(values), **kept}


def convert_saved(amount, source, target, conversion):
    """Convert a stored amount with the exchange rate frozen in this PI."""
    from backend.orders.invoices import money
    amount = Decimal(amount)
    if source == target:
        return money(amount)
    conversion = conversion or {}
    rates = conversion.get('exchange_rates')
    if not (rates and {source,target}.issubset(rates)):
        if conversion.get('usd_inr_rate') and {source,target} == {'USD','INR'}:
            rates = {'USD':'1','INR':conversion['usd_inr_rate']}
        else:
            rates = conversion_rates({source,target})
    # Same operation order as invoices.calculate, so cents always agree.
    return money(amount / Decimal(str(rates[source])) * Decimal(str(rates[target])))


def convert_discount(discount, source, target, conversion):
    """Express a fixed discount value in the target currency; percentages are unchanged."""
    if not discount or discount['type'] not in ('amount','unit_amount') or source == target:
        return discount
    return {**discount,'value':format(convert_saved(discount['value'],source,target,conversion),'.2f')}


def preview_discount(doc):
    """Return the discount in PI currency, and any rate its per-SKU amounts need."""
    # doc['order'] keeps the currency its discount was entered in. The live
    # order (source_state) may have changed currency since this PI was saved.
    discount = convert_discount(doc['order'].get('discount'), doc['order']['currency'],
                                doc['currency'], doc.get('source_conversion'))
    if not discount or not discount.get('line_amounts'):
        return discount, None
    if not discount.get('line_amounts_currency'):
        # Older discounts are in each line's original currency. Lines in a
        # preview are already converted, so read it from the first conversion.
        originals = {str(line['id']):line for line in
                     [*doc['totals']['lines'], *(doc.get('source_conversion') or {}).get('lines',[])]}
        sources = {key:originals[key].get('source_currency') or originals[key]['currency']
                   for key in discount['line_amounts'] if key in originals}
        if len(set(sources.values())) == 1:
            discount = {**discount,'line_amounts_currency':next(iter(sources.values()))}
        else:
            discount = {**discount,'line_amounts_currency':doc['currency'],'line_amounts':{
                key:format(convert_saved(value,sources.get(key,doc['currency']),doc['currency'],
                                         doc.get('source_conversion')),'.2f')
                for key,value in discount['line_amounts'].items()}}
    needed = {discount['line_amounts_currency'],doc['currency']}
    if len(needed) == 1:
        return discount, None
    conversion = doc.get('source_conversion') or {}
    if needed.issubset(conversion.get('exchange_rates') or {}):
        return discount, conversion['exchange_rates']
    if needed == {'USD','INR'} and conversion.get('usd_inr_rate'):
        return discount, conversion['usd_inr_rate']
    return discount, conversion_rates(needed)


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
    if 'consignee_text' not in destination and isinstance(destination.get('consignee_address'), str):
        details = [line for line in consignee.splitlines() if (
            re.match(r'^\s*(?:Country\s*:|Tel(?:/Phone)?\s*:|Telephone\s*:|Phone\s*:|E-?mail\s*:|GST(?:IN|\s*(?:No\.?|Number))?\s*:|PIC\s*:)', line, re.I)
            or line.strip().upper() in COUNTRIES)]
        consignee = '\n'.join([destination['consignee_address'], *details])
    if 'consignee_text' not in destination and any(key in destination for key in ('consignee_emails', 'consignee_phones',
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
    if 'consignee_text' not in destination:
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
    document={'schema_version':2,'reference':reference,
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
        'source_updated_at':state['order']['updated_at']}
    normalize_conditions(document)
    return document if destination.get('pi_preview_text') else sync_locations(document)


def edit(document, edits, *, allow_pi_reference=False):
    from backend.orders.invoices import calculate
    if not isinstance(edits,dict) or set(edits)-{'date','prepared_phone','order','delivery','lines','shipping_charges','bank_charges','terms','amount_in_words','consignee_gst_number','bulk_description','annexure_quantity'}:
        raise ValueError('Invalid PI preview fields. Company details and invoice identity cannot be edited.')
    doc = normalize_conditions(deepcopy(document))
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
        phone(edits['prepared_phone'])  # Validate without removing the displayed formatting.
        doc['prepared_phone']=edits['prepared_phone']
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
    if doc['order']['destination'] != document['order']['destination']:
        sync_locations(doc)
    if 'delivery' in edits:
        if not isinstance(edits['delivery'],dict) or set(edits['delivery'])-{
                'consignee_text','buyer_text','notify_text','instructions','notify_is_same','consignee_emails','consignee_phones',
                'consignee_gst_number','consignee_pic','consignee_address'}:
            raise ValueError('Invalid PI party fields.')
        party_edits=edits['delivery']
        if set(party_edits).issubset({'consignee_text','buyer_text','notify_text','instructions'}):
            delivery=doc['delivery']
            for key in ('consignee_text','buyer_text','notify_text','instructions'):
                if key not in party_edits:continue
                value=party_edits[key]
                if key=='instructions':
                    delivery[key]=text(value,2000,'delivery instructions')
                    continue
                # Validate contacts while retaining the user's original text and formatting.
                if key=='consignee_text':
                    # '*required' is a prompt on the page, not a contact to save.
                    value=strip_required(value)
                    if gst_number(value).strip().lower()=='*required':value=with_gst(value,'')
                    _,party,address=parse_block(without_calling_code_only(value),doc['order']['destination'])
                else:
                    _,party,address=parse_block(value,doc['order']['destination'])
                delivery[key]=value
                if key=='consignee_text':
                    delivery.update(consignee=party,shipping_address=address,
                        consignee_address='\n'.join(filter(None,[party['name'],address.get('line1','')])),
                        consignee_emails=[v.strip() for v in party['email'].split(',') if v.strip()],
                        consignee_phones=[v.strip() for v in party['phone'].split(',') if v.strip()],
                        consignee_gst_number=party['gst_number'],consignee_pic=party['pic'])
                elif key=='buyer_text':
                    delivery['buyer_is_separate']=value.strip()!='(Same as consignee)' and address_only(value,doc['order']['destination']).strip()!=address_only(delivery['consignee_text'],doc['order']['destination']).strip()
                    delivery.update(buyer=party,billing_address=address)
                else:
                    delivery['notify_is_same']=value.strip()=='(Same as consignee)' or address_only(value,doc['order']['destination']).strip()==address_only(delivery['consignee_text'],doc['order']['destination']).strip()
                    delivery['notify_party']={**party,'address':address}
        else:
            snapshot,_,_ = text_delivery(party_edits,doc['delivery'],doc['order']['destination'],True)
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
            validated = validated_preview_line(line,originals[line['id']],doc['currency'])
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
    discount, calculation_rate = preview_discount(doc)
    state['order']['discount'] = discount
    doc['totals'] = calculate(state,doc['currency'],calculation_rate,Decimal(doc['totals']['tax_rate']))
    return doc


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
            values = dict(original)
            for key in ('quantity','unit_price','uom'):
                # An empty input can occur while typing. Keep its last value
                # while still applying the other edits to the print preview.
                if line.get(key) not in (None, ''):
                    values[key] = line[key]
            numeric['lines'].append({key:values[key] for key in LINE_FIELDS})
    for key in ('shipping_charges','bank_charges'):
        if key in edits and edits[key] not in (None, ''):numeric[key]=edits[key]
    # Never silently print stale totals when an item or charge cannot be calculated.
    # Commercial text is applied separately so unfinished addresses remain printable.
    doc = edit(doc,numeric)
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
            for key in ('sku','description','hsn_code','item_condition'):
                value=changes.get(line['id'],{}).get(key)
                if isinstance(value,str):line[key]=value[:20000]
    if doc['order']['destination'] != document['order']['destination']:
        sync_locations(doc)
    return doc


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
        '', strip_required(doc['delivery']['consignee_text']), flags=re.I|re.M)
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
