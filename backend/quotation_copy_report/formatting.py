"""Format recorded quotation-copy details for reporting."""


def describe_copy_type(value):
    """Return the recorded quotation channel and currency, when available."""
    value = str(value or '').strip().lower()
    kind, _, currency = value.rpartition('_')
    channels = {'wa': 'WhatsApp', 'letter': 'Email', 'formal': 'Table'}
    return {
        'type': channels.get(kind, value or 'Unknown'),
        'currency': currency.upper() if currency in ('usd', 'inr') else None,
    }
