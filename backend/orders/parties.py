"""Editable commercial text blocks with validated, compatible contact snapshots."""

import re

from backend.client_leads.details import email, phone, text
from backend.orders.locations import without_gst, phone_block, address_only, CALLING_CODES, COUNTRIES

TEXT_FIELDS = ('consignee_text', 'buyer_text', 'notify_text')
LABELS = {'tel': 'phone', 'tel/phone': 'phone', 'telephone': 'phone', 'phone': 'phone',
          'email': 'email', 'e-mail': 'email', 'pic': 'pic',
          'gst': 'gst_number', 'gst no': 'gst_number', 'gst no.': 'gst_number', 'gst number': 'gst_number',
          'gstin': 'gst_number',
          'country': 'country', 'location': 'location', 'address': 'location'}


def parse_block(value, country=''):
    """Keep every line while validating recognized contact labels.

    The first line is the legal name. Remaining unlabeled lines are the freeform
    address/location; commercial additions stay verbatim in the issued text.
    """
    value = text(value, 4000, 'party text')
    country_match = re.search(r'^Country\s*:\s*(.+)$', value, re.I|re.M)
    value = phone_block(value, country_match[1].strip() if country_match else country)
    lines = [line.strip() for line in value.splitlines() if line.strip()]
    party = {key: '' for key in ('name', 'phone', 'email', 'pic', 'gst_number')}
    unfinished_phone = False
    location = []
    explicit_country = ''
    if lines:
        party['name'] = text(re.sub(r'^(?:name|company)\s*:\s*', '', lines[0], flags=re.I),
                             200, 'legal party name')
    for line in lines[1:]:
        if line.strip().upper() in COUNTRIES:
            explicit_country = line.strip()
            continue
        match = re.fullmatch(r'([^:]+):\s*(.*)', line)
        key = LABELS.get(match[1].strip().lower()) if match else None
        if key == 'country':
            explicit_country = text(match[2], 200, 'country')
        elif key == 'location':
            if match[2]:
                location.append(match[2])
        elif key:
            # Do not silently discard duplicate labels or conflicting contacts.
            content = match[2].strip()
            if key == 'phone' and '*required' in content:
                unfinished_phone = True
            if party[key] and content != party[key]:
                raise ValueError('Use one ' + key.replace('_', ' ') + ' label per party block.')
            party[key] = content.replace('*required', '').strip() if key == 'phone' else ('' if '*required' in content else content)
        else:
            location.append(line)
    raw_emails = party['email']
    if raw_emails:
        addresses = [address.strip() for address in re.split(r'[,\n]+', raw_emails)]
        if any(not address for address in addresses):
            raise ValueError('Enter consignee emails separated by commas.')
        party['email'] = ', '.join(email(address) for address in addresses)
    else:
        party['email'] = ''
    if party['phone']:
        numbers = [value.strip() for value in re.split(r'[,\n]+', party['phone'])]
        normalized = []
        for number_value in numbers:
            if number_value in CALLING_CODES.values() or (unfinished_phone and len(re.sub(r'\D', '', number_value)) < 7):
                normalized.append(number_value)
            else:
                normalized.append(phone(number_value))
        party['phone'] = ', '.join(normalized)
    for key in ('pic', 'gst_number'):
        party[key] = text(party[key], 200, key)
    country = explicit_country or text(country, 200, 'destination')
    if location and country and location[-1].casefold() == country.casefold():
        location.pop()
    address = {'line1': '\n'.join(location), 'country': country} if location or country else {}
    return value, party, address


def text_delivery(data, old, country, draft):
    """New text UI coexists with historical structured delivery records."""
    email_values = data.get('consignee_emails', old.get('consignee_emails') if 'consignee_text' not in data else None)
    phone_values = data.get('consignee_phones', old.get('consignee_phones') if 'consignee_text' not in data else None)
    gst_value = data.get('consignee_gst_number', old.get('consignee_gst_number') if 'consignee_text' not in data else None)
    pic_value = data.get('consignee_pic', old.get('consignee_pic') if 'consignee_text' not in data else None)
    address_value = data.get('consignee_address', old.get('consignee_address') if 'consignee_text' not in data else None)
    if gst_value is not None:
        gst_value = text(gst_value, 200, 'consignee GST number')
    if pic_value is not None:
        pic_value = text(pic_value, 200, 'consignee PIC')
    if address_value is not None:
        address_value = text(address_value, 3800, 'consignee address')
    if email_values is not None:
        if not isinstance(email_values, list) or any(not isinstance(value, str) for value in email_values):
            raise ValueError('Consignee emails must be a list of email addresses.')
        email_values = [email(value) for value in email_values if value.strip()]
    if phone_values is not None:
        if not isinstance(phone_values, list) or any(not isinstance(value, str) for value in phone_values):
            raise ValueError('Consignee phone numbers must be a list of phone numbers.')
        phone_values = [text(value, 40, 'phone') for value in phone_values if value.strip()]
        for value in phone_values:
            phone(value)
    blocks = {}
    parties = {}
    addresses = {}
    for key in TEXT_FIELDS:
        fallback = blocks.get('consignee_text', '')
        linked = key != 'consignee_text' and old.get(key) == old.get('consignee_text')
        value = data.get(key, fallback if linked else old.get(key, fallback))
        if key == 'consignee_text' and any(item is not None for item in
                                            (email_values, phone_values, gst_value, pic_value, address_value)):
            existing_lines = str(value).splitlines()
            if address_value is not None:
                details = [line for line in existing_lines if (
                    re.match(r'^\s*(?:Country\s*:|Tel(?:/Phone)?\s*:|Telephone\s*:|Phone\s*:|E-?mail\s*:|GST(?:IN|\s*(?:No\.?|Number))?\s*:|PIC\s*:)', line, re.I)
                    or line.strip().upper() in COUNTRIES)]
                value = '\n'.join([address_value, *details])
                existing_lines = str(value).splitlines()
            value = '\n'.join(line for line in existing_lines
                              if not re.match(r'^\s*(?:Tel(?:/Phone)?|Telephone|Phone|E-?mail|GST(?:IN|\s*(?:No\.?|Number))?|PIC)\s*:', line, re.I))
            if phone_values:
                value += ('\n' if value else '') + 'Tel/Phone: ' + ', '.join(phone_values)
            if email_values:
                value += ('\n' if value else '') + 'Email: ' + ', '.join(email_values)
            if gst_value:
                value += ('\n' if value else '') + 'GST No.: ' + gst_value
            if pic_value:
                value += ('\n' if value else '') + 'PIC: ' + pic_value
        if key=='notify_text' and isinstance(value,str):value=without_gst(value)
        elif key=='buyer_text' and str(country).strip().upper()!='INDIA' and isinstance(value,str):value=without_gst(value)
        blocks[key], parties[key], addresses[key] = parse_block(value, country)
    if not draft:
        if not parties['consignee_text']['name']:
            raise ValueError('Consignee requires a legal name on the first line.')
        shipping = addresses['consignee_text']
        if not shipping.get('country'):
            raise ValueError('Add a consignee country or order destination.')
    buyer_is_separate=data.get('buyer_is_separate', old.get('buyer_is_separate'))
    if buyer_is_separate is not None and type(buyer_is_separate) is not bool:
        raise ValueError('Buyer separation flag must be true or false.')
    if buyer_is_separate is None:
        buyer_lines='\n'.join(line.strip() for line in blocks['buyer_text'].splitlines() if line.strip())
        consignee_lines='\n'.join(line.strip() for line in address_only(blocks['consignee_text'], country).splitlines() if line.strip())
        buyer_is_separate=buyer_lines.casefold()!=consignee_lines.casefold()
    notify_is_same=data.get('notify_is_same', old.get('notify_is_same'))
    if notify_is_same is not None and type(notify_is_same) is not bool:
        raise ValueError('Notify party separation flag must be true or false.')
    if notify_is_same is None:
        notify_lines='\n'.join(line.strip() for line in blocks['notify_text'].splitlines() if line.strip())
        consignee_lines='\n'.join(line.strip() for line in address_only(blocks['consignee_text'], country).splitlines() if line.strip())
        notify_is_same=notify_lines.casefold()==consignee_lines.casefold()
    if notify_is_same:
        blocks['notify_text']=address_only(blocks['consignee_text'], country)
        parties['notify_text'], addresses['notify_text'] = parse_block(blocks['notify_text'], country)[1:]
    return {
        **blocks,
        'consignee_emails': email_values if email_values is not None else ([item.strip() for item in parties['consignee_text']['email'].split(',') if item.strip()]),
        'consignee_phones': phone_values if phone_values is not None else ([item.strip() for item in parties['consignee_text']['phone'].split(',') if item.strip()]),
        'consignee_gst_number': gst_value if gst_value is not None else parties['consignee_text']['gst_number'],
        'consignee_pic': pic_value if pic_value is not None else parties['consignee_text']['pic'],
        'consignee_address': address_value if address_value is not None else '\n'.join(
            [parties['consignee_text']['name'], *addresses['consignee_text'].get('line1', '').splitlines()]).strip(),
        'buyer_is_separate': buyer_is_separate,
        'notify_is_same': notify_is_same,
        'consignee': parties['consignee_text'],
        'buyer': parties['buyer_text'], 'notify_party': {
            **parties['notify_text'], 'address': addresses['notify_text']},
        'shipping_address': addresses['consignee_text'],
        'billing_address': addresses['buyer_text'],
        'instructions': text(data.get('instructions', old.get('instructions', '')),
                             2000, 'delivery instructions'),
    }, None, None
