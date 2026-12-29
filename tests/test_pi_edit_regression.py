"""PI quantity, condition and unsaved print edits stay in sync."""
import unittest
from unittest.mock import patch

import test_native_pi
import test_clients_orders
from backend.orders.service import ITEM_CONDITIONS
from backend import database


class PiEditRegressionTests(unittest.TestCase):
    setUpBase = test_native_pi.NativePiTests.setUpBase
    setUp = test_native_pi.NativePiTests.setUp
    preview = test_native_pi.NativePiTests.preview
    as_user = test_native_pi.NativePiTests.as_user
    create = test_native_pi.NativePiTests.create
    assign = test_native_pi.NativePiTests.assign
    enquiry = test_native_pi.NativePiTests.enquiry
    share = test_native_pi.NativePiTests.share

    def direct(self, **changes):
        # PI references are assigned at issuance, including in test fixtures.
        changes.pop('pi_reference', None)
        changes['lines'] = [{'sku':'PART', 'description':'Original description',
                             'quantity':'1', 'unit_price':'12.34', 'currency':'USD', 'manual_entry':1,
                             'hsn_code':'85371090', 'item_condition':'Used / Second Hand', 'uom':'PCs'}]
        return test_clients_orders.WorkspaceTests.direct(self, **changes)

    def test_quantity_condition_and_print_use_current_edits(self):
        preview = self.preview()
        url = self.base + '/preview/' + preview['preview_id']
        cells = [cell for section in preview['layout']['sections'] for row in section['rows']
                 for cell in row if cell.get('field') == 'lines.0.item_condition']
        self.assertEqual([value for value, _ in cells[0]['options']][1:], list(ITEM_CONDITIONS))
        line = {key:preview['document']['totals']['lines'][0][key] for key in
                ('id','sku','description','hsn_code','item_condition','uom','quantity','unit_price')}
        line.update(quantity='10', description='Edited description', item_condition='Refurbished', uom='Lot')
        calculated = self.client.post(url + '/calculate', json={'lines':[line]})
        self.assertEqual(calculated.status_code, 200, calculated.json)
        self.assertEqual(calculated.json['totals']['lines'][0]['line_total'], '123.40')
        with patch('backend.orders.pi_preview.pi_exports.pdf', return_value=b'%PDF-test') as render:
            printed = self.client.post(url + '/print', json={'lines':[line]})
        self.assertEqual(printed.status_code, 200, printed.json)
        printed_line = render.call_args.args[0]['totals']['lines'][0]
        for key, expected in [('quantity','10'), ('line_total','123.40'), ('description','Edited description'),
                              ('item_condition','Refurbished'), ('uom','Lot')]:
            self.assertEqual(printed_line[key], expected)
        saved = self.client.put(url, json={'lines':[line]})
        self.assertEqual(saved.status_code, 200, saved.json)
        self.assertEqual(saved.json['document']['totals']['lines'][0]['line_total'], '123.40')

    def test_fixed_unit_discount_scales_with_quantity_in_print(self):
        connection = database.get_db()
        try:
            with connection:
                connection.execute("UPDATE app_settings SET value='50' WHERE key='max_pi_discount_percent'")
        finally:
            connection.close()
        discount = self.client.put(f'/api/orders/{self.order_id}/discount', json={
            'type':'unit_amount', 'value':'2.00', 'scope':'all', 'line_ids':[], 'show_on_pi':True})
        self.assertEqual(discount.status_code, 200, discount.json)
        preview = self.preview()
        url = self.base + '/preview/' + preview['preview_id']
        line = {key:preview['document']['totals']['lines'][0][key] for key in
                ('id','sku','description','hsn_code','item_condition','uom','quantity','unit_price')}
        line['quantity'] = '10'
        result = self.client.post(url + '/calculate', json={'lines':[line]})
        self.assertEqual(result.status_code, 200, result.json)
        calculated = result.json['totals']['lines'][0]
        self.assertEqual(calculated['line_total'], '103.40')
        self.assertIn('-20.00', calculated['discount_label'])
        with patch('backend.orders.pi_preview.pi_exports.pdf', return_value=b'%PDF-test') as render:
            printed = self.client.post(url + '/print', json={'lines':[line]})
        self.assertEqual(printed.status_code, 200, printed.json)
        self.assertEqual(render.call_args.args[0]['totals']['lines'][0]['line_total'], '103.40')
