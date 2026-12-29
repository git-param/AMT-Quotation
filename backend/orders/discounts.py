"""PI discount validation and deterministic cent-based allocation."""
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
from backend.enquiries.lines import number

CENT = Decimal('0.01')


def validate(value, lines, rates=None):
    if value is None:
        return None
    allowed = {'type', 'value', 'scope', 'line_ids', 'show_on_pi'}
    optional = {'line_percentages', 'line_amounts', 'line_amounts_currency', 'round_to_ten'}
    if not isinstance(value, dict) or set(value) - allowed - optional or not allowed.issubset(value) or len(set(value) & {'line_percentages','line_amounts'}) > 1:
        raise ValueError('Provide the discount type, value, scope, SKU lines and PI visibility.')
    if 'round_to_ten' in value and type(value['round_to_ten']) is not bool:
        raise ValueError('Choose whether to round all SKU prices to the nearest ten.')
    if value['type'] not in ('percent', 'amount', 'unit_amount') or value['scope'] not in ('all', 'single', 'multiple', 'total'):
        raise ValueError('Choose a valid discount type and target.')
    if value['type'] == 'unit_amount' and value['scope'] == 'total':
        raise ValueError('A per-unit discount must target SKU lines.')
    if type(value['show_on_pi']) is not bool:
        raise ValueError('Choose whether to show the discount on the PI.')
    ids = value['line_ids']
    if not isinstance(ids, list) or any(type(i) is not int for i in ids) or len(set(ids)) != len(ids):
        raise ValueError('Choose unique SKU lines for the discount.')
    if value['scope'] in ('all', 'total') and ids:
        raise ValueError('All SKU and total discounts do not accept selected lines.')
    if (value['scope'] == 'single' and len(ids) != 1) or (value['scope'] == 'multiple' and not ids):
        raise ValueError('Select the SKU lines to discount.')
    if set(ids) - {line['id'] for line in lines}:
        raise ValueError('Choose active SKU lines belonging to this order.')
    maximum = Decimal('999999999.99')
    scaled = number(value['value'], 2, maximum, not bool(value.get('line_percentages') or value.get('line_amounts')))
    if not lines:
        raise ValueError('Add SKU lines before giving a discount.')
    if value['type'] == 'percent':
        from backend.orders.policy import check_percent
        percentages = value.get('line_percentages')
        if percentages is not None and not isinstance(percentages, dict):
            raise ValueError('Set a target price for every selected SKU.')
        if not value.get('line_percentages'):
            check_percent(Decimal(scaled)/100)
    percentages = value.get('line_percentages')
    amounts = value.get('line_amounts')
    amounts_currency = value.get('line_amounts_currency')
    if amounts_currency is not None and (amounts is None or amounts_currency not in ('USD','INR','AED','GBP','EUR','SGD')):
        raise ValueError('Choose a valid currency for the per-SKU discount amounts.')
    per_line = percentages if percentages is not None else amounts
    if per_line is not None:
        expected_ids = {str(line['id']) for line in lines} if value['scope'] == 'all' else {str(i) for i in ids}
        if not isinstance(per_line, dict) or set(per_line) != expected_ids:
            raise ValueError('Set a target price for every selected SKU.')
        clean = {}
        clean_amounts = {}
        from backend.orders.policy import check_percent, check_reduction
        by_id = {str(line['id']): line for line in lines}
        for raw_id, raw_discount in per_line.items():
            if amounts is not None:
                discount_amount = Decimal(number(raw_discount, 2, maximum, False)) / 100
                source = by_id[raw_id]
                base = Decimal(source.get('catalog_original_price') or source['unit_price'])
                if amounts_currency and amounts_currency != source['currency']:
                    factors = {'USD': Decimal(1), **{
                        code: Decimal(str(rate)) for code, rate in (rates or {}).items()
                        if rate is not None}}
                    if source['currency'] not in factors or amounts_currency not in factors:
                        raise ValueError('Configure exchange rates before entering a discount in a different currency.')
                    base = base / factors[source['currency']] * factors[amounts_currency]
                # Compare in cents, like the final price: 20% of 180.99 is 36.20.
                base = base.quantize(CENT, rounding=ROUND_HALF_UP)
                check_reduction(base, base - discount_amount, sku=source.get('sku', ''))
                pct = discount_amount / base * 100 if base else Decimal(0)
                clean_amounts[raw_id] = format(discount_amount, '.2f')
            else:
                # number() scales by the requested 6 decimals, so undo all six.
                # Dividing by 100 turned 10% into 100000% and refused every discount.
                pct = Decimal(number(raw_discount, 6, Decimal('100'), False)) / 1000000
                check_percent(pct)
            clean[raw_id] = format(pct, '.6f').rstrip('0').rstrip('.')
        value = {**value, 'line_percentages': clean}
        if amounts is not None:
            value['line_amounts'] = clean_amounts
    return {**value, 'round_to_ten':value.get('round_to_ten',False),
            'value': format(Decimal(scaled) / 100, '.2f')}


def apply(lines, discount, convert_amount, currency):
    """Fixed SKU amounts apply per line; a total discount excludes freight/tax."""
    result = [dict(line, gross_total=line['line_total'], discount_amount='0.00') for line in lines]
    for line in result:
        line.pop('discount_label', None)
        line.pop('net_unit_price', None)
        line.pop('policy_net_total', None)
    if not discount:
        return result, Decimal(0), Decimal(0)
    selected = [line for line in result if discount['scope'] in ('all', 'total') or line['id'] in discount['line_ids']]
    if discount['scope'] in ('single', 'multiple') and len(selected) != len(discount['line_ids']):
        raise ValueError('A discounted SKU was removed. Update the discount selection before generating a PI.')
    base = sum((Decimal(line['line_total']) for line in selected), Decimal(0))
    value = Decimal(discount['value'])
    if discount['type']=='percent':
        from backend.orders.policy import check_percent
        check_percent(value)
    def deduction(gross, line_id=None, quantity=1, source_currency=None):
        pct = Decimal(discount.get('line_percentages', {}).get(str(line_id), discount['value']))
        line_amount=discount.get('line_amounts',{}).get(str(line_id))
        amount = (convert_amount(Decimal(line_amount),discount.get('line_amounts_currency') or source_currency)*Decimal(quantity) if line_amount is not None
                  else (gross * pct / 100).quantize(CENT, rounding=ROUND_HALF_UP) if discount.get('line_percentages') or discount['type'] == 'percent'
                  else convert_amount(value) * Decimal(quantity) if discount['type'] == 'unit_amount'
                  else convert_amount(value))
        from backend.orders.policy import check_reduction
        # Only per-unit discounts scale with quantity, so only they use the
        # per-unit rounding of the limit.
        per_unit = line_amount is not None or (discount['type'] == 'unit_amount' and not discount.get('line_percentages'))
        check_reduction(gross,gross-amount,quantity=quantity if per_unit else 1)
        if amount > gross:
            raise ValueError('Discount cannot exceed the amount being discounted.')
        return amount
    total_discount = deduction(base) if discount['scope'] == 'total' else Decimal(0)
    allocated = Decimal(0)
    for index, line in enumerate(selected):
        gross = Decimal(line['line_total'])
        if discount['scope'] == 'total':
            # Allocate order discounts over item rates so every PI format
            # shows the reduced per-item price and reconciles at the line level.
            cumulative = sum((Decimal(item['gross_total']) for item in selected[:index+1]), Decimal(0))
            amount = ((total_discount * cumulative / base).quantize(CENT, rounding=ROUND_HALF_UP) - allocated
                      if base else Decimal(0))
            amount = min(amount, gross, total_discount - allocated)
            if index == len(selected) - 1:
                amount = total_discount - allocated
            allocated += amount
            # The order total was already checked against the limit. Spreading
            # it over lines can move a cent between them, so check each line's
            # exact share instead of refusing the PI for that rounding cent.
            share = (total_discount * gross / base).quantize(CENT, rounding=ROUND_DOWN) if base else Decimal(0)
            line['policy_net_total'] = format(gross - share, '.2f')
        else:
            amount = deduction(gross, line['id'], line['quantity'],line.get('source_currency') or line['currency'])
        line['discount_amount'] = format(amount, '.2f')
        line['line_total'] = format(gross - amount, '.2f')
        line['net_unit_price'] = format((gross-amount)/Decimal(line['quantity']), '.8f')
        if discount['show_on_pi']:
            pct_label = discount.get('line_percentages', {}).get(str(line['id']), discount['value']) + '%'
            unit_amount = discount.get('line_amounts', {}).get(str(line['id']))
            label = ((discount.get('line_amounts_currency') or line.get('source_currency') or currency) + ' ' + unit_amount + ' / unit' if unit_amount is not None
                     else pct_label if discount['type'] == 'percent' else currency + ' ' + format(amount, '.2f'))
            line['discount_label'] = 'Discount: ' + label + ' (-' + format(amount, '.2f') + ')'
    line_discount = sum((Decimal(line['discount_amount']) for line in result), Decimal(0))
    if discount.get('round_to_ten'):
        ten=Decimal('1E1')
        for line in result:
            line['policy_net_total']=line['line_total']
            quantity=Decimal(line['quantity'])
            rounded=(Decimal(line['line_total'])/quantity).quantize(ten,rounding=ROUND_HALF_UP)
            final_total=rounded*quantity
            line['line_total']=format(final_total,'.2f')
            line['discount_amount']=format(Decimal(line['gross_total'])-final_total,'.2f')
            line['net_unit_price']=format(rounded,'.2f')
            if discount['show_on_pi'] and line.get('discount_label'):
                amount=Decimal(line['discount_amount'])
                sign='-' if amount>=0 else '+'
                line['discount_label']=line['discount_label'].rsplit(' (',1)[0]+' ('+sign+format(abs(amount),'.2f')+')'
        line_discount=sum((Decimal(line['discount_amount']) for line in result),Decimal(0))
    return result, Decimal(0), (line_discount if discount.get('round_to_ten')
        else total_discount if discount['scope'] == 'total' else line_discount)
