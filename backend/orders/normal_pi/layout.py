"""Established company PI grid, shared by the native exports and editor.

Column widths and emphasis follow the original A:K company Excel layout. This
is a layout definition only; it never opens a workbook or changes PI amounts.
"""
from decimal import Decimal
import re
from backend.orders.locations import party_parts, address_only, COUNTRIES, party_country, gst_number, with_gst
from backend.orders.contact_markers import add_required, order_contacts
from backend.orders.terms_config import TERMS_BY_CURRENCY, RETURN_POLICY_TEXT, RETURN_POLICY_LABEL

WIDTHS = [5,15.85546875,19.5703125,11.7109375,14.42578125,
          15.7109375,8.7109375,8,16,8.7109375,8.140625]
ITEM_HEADING = 'Electronics and Electrical Spare Parts'
SHIPPING_NOTICE = ('Please note that the shipment will be dispatched and the final shipping documents '
                   'will be prepared as per the Proforma Invoice. Kindly confirm on the same email '
                   'to avoid any changes after order processing.')
LEGAL_NOTICE = ('This is a computer-generated Proforma Invoice - © Aeliya Marine Tech Private Limited')


def shipping_notice(doc):
    """The order destination, rather than invoice currency, controls this note."""
    destination = ((doc.get('order') or {}).get('destination') or '').strip()
    if not destination:
        consignee = (doc.get('delivery') or {}).get('consignee_text') or ''
        match = re.search(r'^\s*Country\s*:\s*(.+?)\s*$', consignee, re.I | re.M)
        destination = match[1] if match else ''
    if not destination:
        source_delivery = (doc.get('source_state') or {}).get('delivery') or {}
        destination = (source_delivery.get('shipping_address') or {}).get('country') or ''
    destination = destination.strip().casefold()
    return SHIPPING_NOTICE if destination and destination not in ('india', 'in') else ''


def display_uom(unit):
    return 'Set' if unit.lower() == 'set' else unit


def rate_heading(lines):
    units = {display_uom(line.get('uom') or 'PCs') for line in lines}
    if len(units) <= 1:
        return 'Rate / ' + next(iter(units), 'PCs')
    return 'Rate / PCs\nor\nRate / Lot' if 'PCs' in units else 'Rate / Lot'


def terms(doc):
    if 'terms' in doc:
        text = doc['terms']
        if RETURN_POLICY_LABEL.casefold() not in text.casefold():
            count = len(text.splitlines())
            text = text.rstrip() + ('\n' if text.strip() else '') + f'{count + 1}. {RETURN_POLICY_TEXT}'
        return text
    values = list(TERMS_BY_CURRENCY.get(doc['currency'], TERMS_BY_CURRENCY['USD']))
    for index,value in enumerate(values):
        match=re.match(r'^(\s*\d+[.)]\s*)?PAYMENT\b',value,re.I)
        if match:
            payment_terms=re.sub(r'\badvance\b','ADVANCE',doc['order']['payment_terms'],flags=re.I)
            values[index]=(match[1] or '')+'PAYMENT '+payment_terms
    values.append(f'{len(values) + 1}. {RETURN_POLICY_TEXT}')
    return '\n'.join(values)


def layout(doc):
    def c(col,span,text='',style='',field=None,label='',value=None,**extra):
        return dict(col=col,span=span,text=str(text),style=style,field=field,
                    label=label,value=value,**extra)
    def editable(col,span,label,value,path,style='',**extra):
        return c(col,span,label+str(value),style,path,label,value,**extra)
    def party_cell(col,span,value,path,**extra):
        buyer_country=''
        editor_value=value
        if path=='delivery.buyer_text':
            source=(doc.get('source_state') or {}).get('delivery') or {}
            fallback=(source.get('billing_address') or {}).get('country') or ''
            if not doc['delivery'].get('buyer_is_separate'):
                fallback=doc['order'].get('destination','')
            buyer_country=party_country(value,fallback)
        if path in ('delivery.buyer_text','delivery.notify_text'):
            linked=doc['delivery'].get('notify_is_same')
            separate=doc['delivery'].get('buyer_is_separate') if path=='delivery.buyer_text' else (None if linked is None else not linked)
            if separate is None:
                separate=value.strip() not in ('(Same as consignee)',address_only(doc['delivery']['consignee_text'],doc['order'].get('destination','')).strip())
            if not separate:
                editor_value='\n'.join(line for line in doc['delivery']['consignee_text'].splitlines()
                    if not re.match(r'^\s*(?:GST(?:IN|\s*(?:No\.?|Number))?|Tel(?:/Phone)?|Telephone|Phone|PIC|E-?mail)\s*:',line,re.I))
                value='(Same as consignee)'
        primary,secondary=party_parts(value,doc.get('order',{}).get('destination',''))
        display='\n\n'.join(part for part in (primary,secondary) if part)
        display=re.sub(r'^\s*Country\s*:\s*','',display,flags=re.I|re.M)
        return c(col,span,display,field=path,value=value,editor_value=editor_value,
                 multiline=True,party=True,**({'buyer_country':buyer_country} if path=='delivery.buyer_text' else {}),**extra)
    order,total=doc['order'],doc['totals']
    # Prompt for missing contacts here so preview, PDF and Excel always agree.
    consignee_text=add_required(doc['delivery']['consignee_text'])
    if (order.get('destination','').strip().upper()=='INDIA' and not gst_number(consignee_text)
            and not gst_number(doc['delivery']['buyer_text'])):
        consignee_text=with_gst(consignee_text,'*required')
    countries={*COUNTRIES,'INDIA',order.get('destination','')}
    consignee_text=order_contacts(consignee_text,countries)
    buyer_text=order_contacts(doc['delivery']['buyer_text'],countries)
    notify_text=order_contacts(doc['delivery']['notify_text'],countries)
    seller=list(doc['company']['seller'])
    office_addresses=list(doc['company'].get('office_addresses', []))
    prepared_label='Prepared By: '+doc['prepared_by']
    prepared_length=len(prepared_label)
    metadata_label_span=2 if prepared_length<=24 else 3 if prepared_length<=34 else 4
    metadata_value_span=6-metadata_label_span
    metadata_value_col=5+metadata_label_span
    destination_prefix=' ' if order['delivery_terms']=='EXW' and order['destination'].strip().upper()=='INDIA' else 'basis '
    destination_cell=editable(metadata_value_col,metadata_value_span,destination_prefix,order['destination'],'order.destination',aria='Destination country')
    if order['delivery_terms']=='EXW' and order['destination'].strip().upper()=='INDIA':
        destination_cell['display_text']=order['destination']
    date_parts=re.fullmatch(r'(\d{4})-(\d{2})-(\d{2})',doc['date'])
    date_display='/'.join((date_parts[3],date_parts[2],date_parts[1])) if date_parts else doc['date']
    metadata=[
        [c(5,metadata_label_span,'Proforma Invoice No:'),editable(metadata_value_col,metadata_value_span,'',doc['reference'],'order.pi_reference','bold',aria='Proforma Invoice No.')],
        [c(5,metadata_label_span,'Proforma Invoice Date:','date_label'),editable(metadata_value_col,metadata_value_span,'',doc['date'],'date',type='date',aria='Proforma Invoice Date',display_text=date_display)],
        [c(5,metadata_label_span,'Purchase Order:'),editable(metadata_value_col,metadata_value_span,'',order['po_reference'],'order.po_reference',aria='Purchase Order')],
        [c(5,metadata_label_span,prepared_label,nowrap=True),editable(metadata_value_col,metadata_value_span,'Tel: ',doc.get('prepared_phone',''),'prepared_phone',type='tel',aria='Tel')],
        [editable(5,6,'Payment Terms: ',order['payment_terms'],'order.payment_terms','bold',line_top=True)],
        [dict(editable(5,metadata_label_span,'Delivery Terms: ',order['delivery_terms'],'order.delivery_terms',options=[('DAP','DAP'),('EXW','Ex-work')],aria='Delivery terms'),
              display_text='Delivery Terms: '+('Ex-work' if order['delivery_terms']=='EXW' else order['delivery_terms'])),
         destination_cell]]
    header=[]
    for index in range(7):
        left=c(0,5,'Supplier','bold') if index==0 else c(0,5,seller[index-1] if index<=len(seller) else '')
        if index<5:right=metadata[index]
        elif index==5:right=metadata[5]
        else:right=[editable(5,3,'Delivery Time: ',order['delivery_time'],'order.delivery_time'),
                    editable(8,3,'Dispatch By: ',order['dispatch_method'],'order.dispatch_method')]
        for offset,cell in enumerate(right):
            cell['open_left'] = offset>0
            cell['open_right'] = offset<len(right)-1
            if index<4:cell['header_metadata'] = True
        header.append([left,*right])
    # Additional configured seller lines are retained, rather than discarded.
    for value in seller[6:]:header.append([c(0,5,value),c(5,6)])
    parties=[
        [c(0,5,'Consignee','bold'),c(5,6,'Buyer Details','bold')],
        [party_cell(0,5,consignee_text,'delivery.consignee_text',editor_rows=3),
         party_cell(5,6,buyer_text,'delivery.buyer_text')],
        [c(0,5,'',placeholder=True),c(5,6,'Notify Details','bold',line_top=True)],
        [c(0,5,'',placeholder=True),party_cell(5,6,notify_text,'delivery.notify_text')]]
    primary,secondary=party_parts(consignee_text,doc.get('order',{}).get('destination',''))
    parties[1][0]['text']=primary
    parties[1][0]['bottom_contacts']=True
    parties[-1][0].update(text=secondary,bottom_aligned=True,
                          party=True,field='delivery.consignee_text')
    parties[-1][0]['text']=re.sub(r'^\s*Country\s*:\s*','',parties[-1][0]['text'],flags=re.I|re.M)
    item_header=[c(start,span,label,'head') for start,span,label in
        [(0,1,'Sr. No'),(1,3,'Description'),(4,1,'HSN Code'),(5,1,'Condition'),
         (6,2,'Quantity'),(8,1,rate_heading(total['lines'])),(9,2,'Total Amount')]]
    next(cell for cell in item_header if cell['col'] == 8)['rate_heading'] = True
    items=[item_header]
    for index,line in enumerate(total['lines']):
        prefix=f'lines.{index}.'
        items.append([c(0,1,index+1,'center'),
            editable(1,3,'',line['description'],prefix+'description',multiline=True),
            editable(4,1,'',line['hsn_code'],prefix+'hsn_code','center',readonly=bool(doc.get('shared_hsn_code'))),
            editable(5,1,'',line['item_condition'],prefix+'item_condition','center'),
            editable(6,2,'',line['quantity'],prefix+'quantity','center',uom=display_uom(line['uom']),uom_field=prefix+'uom',type='number'),
            editable(8,1,'',line['unit_price'],prefix+'unit_price','amount',type='number'),
            editable(9,2,'',line['line_total'],prefix+'line_total','amount',numeric=True,type='number',calculated=f'lines.{index}.line_total')])
        if line.get('discount_label'):
            items[-1][1]['discount_note'] = line['discount_label']
            items[-1][1]['text'] += '\n' + line['discount_label']
            items[-1][1]['display_text'] = items[-1][1]['text']
        if line.get('net_unit_price'):
            items[-1][-2]['text'] = line['net_unit_price']
            items[-1][-2]['display_text'] = line['net_unit_price']
            items[-1][-2]['value'] = line['net_unit_price']
            items[-1][-2]['discounted_rate'] = True
        if line.get('net_unit_price') or Decimal(line.get('discount_amount', '0')):
            items[-1][-1]['readonly'] = True
    # Every normal PI starts its item list with the default description heading.
    if doc.get('pi_format','normal') == 'normal':
        items.insert(1,[c(cell['col'],cell['span'],ITEM_HEADING if cell['col']==1 else '')
                        for cell in item_header])
    if len(total['lines']) != 1:
        while len(items)<5:items.append([c(cell['col'],cell['span']) for cell in item_header])
    bank=[c(0,8,'BANK DETAIL','bank_title')]+[c(0,8,value,'bold') for value in doc['company']['bank']]
    bank.append(c(0,8,doc['company'].get('bank_charges',''),'warning'))
    tax_label=f'GST {(Decimal(total["tax_rate"])*100).normalize():f}%'
    free=Decimal(total['shipping'])==0
    shipping=(editable(9,2,'',total['shipping'],'shipping_charges','amount',type='number',free=free,display_text='Free' if free else total['shipping']),'Shipping')
    summaries=[(c(9,2,total['subtotal'],'amount',numeric=True,calculated='subtotal'),'Sub Total')]
    if Decimal(total.get('bank_charges', '0')):
        summaries.append((editable(9,2,'',total['bank_charges'],'bank_charges','amount',type='number',calculated='bank_charges'),'Bank Charges'))
    summaries.append(shipping)
    if Decimal(total.get('summary_discount', '0')):
        discount=(c(9,2,'-'+total['summary_discount'],'amount',numeric=True), 'Discount')
        if doc['currency']=='INR':
            summaries=[(c(9,2,total['goods_total'],'amount',numeric=True,calculated='goods_total'),'Goods Subtotal'),
                       discount,
                       (c(9,2,total['subtotal'],'amount',numeric=True,calculated='subtotal'),'Net Subtotal'),
                       shipping]
            if Decimal(total.get('bank_charges', '0')):
                summaries.insert(-1,(editable(9,2,'',total['bank_charges'],'bank_charges','amount',type='number',calculated='bank_charges'),'Bank Charges'))
        else:
            summaries.insert(0, discount)
    shipping_index=next((index for index,item in enumerate(summaries) if item[1]=='Shipping'),None)
    subtotal_index=next((index for index,item in enumerate(summaries)
                         if item[1] in ('Sub Total','Goods Subtotal','Net Subtotal')),None)
    if shipping_index is not None and subtotal_index is not None and shipping_index>subtotal_index:
        summaries.insert(subtotal_index,summaries.pop(shipping_index))
    if Decimal(total['tax_rate']):summaries.append((c(9,2,total['tax'],'amount',numeric=True,calculated='tax'),tax_label))
    count=max(len(bank),len(summaries)+1)
    bank_rows=[]
    for index in range(count):
        left=bank[index] if index<len(bank) else c(0,8)
        start=count-len(summaries)
        if index>=start:
            amount,label=summaries[index-start];right=[c(8,1,label,'center'),amount]
        else:right=[c(8,1),c(9,2)]
        bank_rows.append([left,*right])
    amount_in_words=doc.get('amount_in_words') or total['amount_in_words']
    bank_rows.append([c(0,2,'Amount In Word','bold'),
                      editable(2,6,'',amount_in_words,'amount_in_words','bold',
                               aria='Amount in words',multiline=True,calculated='amount_in_words'),
                      c(8,1,'Grand Total','bold',center=True),c(9,2,total['grand_total'],'bold_amount',numeric=True,calculated='grand_total')])
    clauses=[[c(0,11,'Terms & Conditions:-','bold')]]
    term_text = terms(doc)
    for index,value in enumerate(term_text.splitlines() or ['']):
        final=bool(re.match(r'^\s*\d+[.)]\s*THE FINAL TAX (?:INVOICE|INVOICE)',value,re.I))
        clauses.append([c(0,11,value,'final_term' if final else 'terms',
            field='terms' if index==0 else None, value=term_text if index==0 else None,
            multiline=True, aria='Terms and conditions', preview_hidden=index>0)])
    return {'widths':WIDTHS,'currency':doc['currency'],'shipping_notice':shipping_notice(doc),
        'office_addresses':office_addresses,'legal_notice':LEGAL_NOTICE,'sections':[
        {'name':'title','rows':[[c(0,11,'PROFORMA INVOICE','title')]]},
        {'name':'header','rows':header},{'name':'parties','rows':parties},
        {'name':'items','rows':items},{'name':'bank','rows':bank_rows},
        {'name':'terms','rows':clauses}]}
