from backend.quotation_copy_report.formatting import describe_copy_type


def test_recorded_copy_types():
    for code, channel, currency in (
        ('wa_usd', 'WhatsApp', 'USD'),
        ('letter_inr', 'Email', 'INR'),
        ('formal_usd', 'Table', 'USD'),
    ):
        assert describe_copy_type(code) == {'type': channel, 'currency': currency}


def test_unknown_copy_type_does_not_invent_currency():
    assert describe_copy_type(None) == {'type': 'Unknown', 'currency': None}
    assert describe_copy_type('legacy') == {'type': 'legacy', 'currency': None}
