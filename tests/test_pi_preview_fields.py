"""Regression coverage for partial PI preview saves and persisted party text."""
import json
import unittest
from unittest.mock import patch

import test_clients_orders
from backend import database


class PreviewFieldPersistenceTests(unittest.TestCase):
    setUpBase=test_clients_orders.WorkspaceTests.setUp
    direct=test_clients_orders.WorkspaceTests.direct
    as_user=test_clients_orders.WorkspaceTests.as_user
    create=test_clients_orders.WorkspaceTests.create
    assign=test_clients_orders.WorkspaceTests.assign
    enquiry=test_clients_orders.WorkspaceTests.enquiry
    share=test_clients_orders.WorkspaceTests.share

    def setUp(self):
        self.setUpBase()
        self.consignee=('Consignee Ltd\n12 Harbour Road\nSuite 4\nUSA\n'
                        'Tel/Phone: +1 202 555 0123\nPIC: Jane Doe\nEmail: jane@example.com')
        self.buyer=('Buyer Ltd\n34 Market Street\nCANADA\n'
                    'Tel/Phone: +1 416 555 0199\nEmail: buyer@example.com')
        result=self.direct(lines=[{'sku':'PART','description':'Part','quantity':'3','unit_price':'12.34','currency':'USD','hsn_code':'85371090','item_condition':'Used / Second Hand','uom':'PCs','manual_entry':True}],delivery={'consignee_text':self.consignee,'buyer_text':self.buyer,
            'buyer_is_separate':True,'notify_text':'Notify Ltd\n88 Dock Road','notify_is_same':False})
        self.order_id=result['order']['id']
        self.base=f'/api/orders/{self.order_id}/invoices/preview'
        self.rate=patch('backend.quotation_tool.shopify.get_inr_rate',return_value=80)
        self.rate.start();self.addCleanup(self.rate.stop)

    def preview(self):
        response=self.client.post(self.base,json={'currency':'USD'})
        self.assertEqual(response.status_code,201,response.json)
        return response.json

    def snapshot(self):
        db=database.get_db()
        try:
            row=db.execute('SELECT snapshot_json FROM order_delivery_versions WHERE order_id=? ORDER BY id DESC LIMIT 1',
                           (self.order_id,)).fetchone()
            return json.loads(row[0])
        finally:db.close()

    def test_individual_and_multiple_party_edits_survive_reopen(self):
        preview=self.preview()
        url=self.base+'/'+preview['preview_id']
        original=self.snapshot()
        initial=preview['document']['delivery']
        self.assertIn('12 Harbour Road',initial['consignee_text'])
        self.assertIn('+1 202 555 0123',initial['consignee_text'])
        updated=initial['consignee_text'].replace('12 Harbour Road','15 Harbour Road')
        response=self.client.put(url,json={'delivery':{'consignee_text':updated}})
        self.assertEqual(response.status_code,200,response.json)
        saved=self.snapshot()
        self.assertEqual(saved['consignee_text'],updated)
        self.assertEqual(saved['buyer_text'],original['buyer_text'])
        self.assertEqual(saved['notify_text'],original['notify_text'])
        self.assertIn('Tel/Phone: +1 202 555 0123',saved['consignee_text'])
        buyer=initial['buyer_text'].replace('34 Market Street','56 Market Street').replace('buyer@example.com','accounts@example.com')
        consignee=updated.replace('Jane Doe','Alex Doe').replace('+1 202 555 0123','+1 202 555 0188')
        response=self.client.put(url,json={'delivery':{'buyer_text':buyer,'consignee_text':consignee},
                                           'order':{'po_reference':'PO/456'}})
        self.assertEqual(response.status_code,200,response.json)
        saved=self.snapshot()
        self.assertEqual(saved['buyer_text'],buyer)
        self.assertEqual(saved['consignee_text'],consignee)
        self.assertEqual(saved['notify_text'],original['notify_text'])
        self.assertEqual(response.json['document']['order']['po_reference'],'PO/456')
        reopened=self.preview()['document']['delivery']
        self.assertEqual(reopened['consignee_text'],consignee)
        self.assertEqual(reopened['buyer_text'],buyer)
        db=database.get_db()
        try:
            count=db.execute('SELECT count(*) FROM order_delivery_versions WHERE order_id=?',(self.order_id,)).fetchone()[0]
            row=db.execute('SELECT document_json FROM invoice_previews WHERE id=?',(preview['preview_id'],)).fetchone()
            self.assertEqual(json.loads(row[0])['delivery']['consignee_text'],consignee)
        finally:db.close()
        self.assertEqual(self.client.put(url,json={}).status_code,200)
        db=database.get_db()
        try:self.assertEqual(db.execute('SELECT count(*) FROM order_delivery_versions WHERE order_id=?',(self.order_id,)).fetchone()[0],count)
        finally:db.close()

    def test_optional_contacts_do_not_block_or_move_into_address(self):
        preview=self.preview()
        url=self.base+'/'+preview['preview_id']
        value='Consignee Ltd\n99 Dock Road\nUSA\nTel/Phone: +1 202 555 0100'
        response=self.client.put(url,json={'delivery':{'consignee_text':value}})
        self.assertEqual(response.status_code,200,response.json)
        self.assertEqual(self.snapshot()['consignee_text'],value)
        self.assertEqual(self.snapshot()['consignee_address'],'Consignee Ltd\n99 Dock Road')
        self.assertNotIn('*required',response.json['document']['delivery']['consignee_text'])
        self.assertEqual(self.preview()['document']['delivery']['consignee_text'],value)
    def test_reopen_resumes_saved_preview_only_fields_and_issued_snapshot(self):
        preview=self.preview()
        url=self.base+'/'+preview['preview_id']
        response=self.client.put(url,json={'amount_in_words':'Custom amount wording',
                                           'prepared_phone':'+1 202 555 0111'})
        self.assertEqual(response.status_code,200,response.json)
        resumed=self.client.post(self.base,json={'currency':'USD','resume':True})
        self.assertEqual(resumed.status_code,201,resumed.json)
        self.assertEqual(resumed.json['preview_id'],preview['preview_id'])
        self.assertEqual(resumed.json['document']['amount_in_words'],'Custom amount wording')
        self.assertEqual(resumed.json['document']['prepared_phone'],'+1 202 555 0111')
        with patch('backend.orders.pi_preview.render_invoice_files',return_value=(b'xlsx',b'pdf')):
            issued=self.client.post(self.base.replace('/preview','/issue'),json={'preview_id':preview['preview_id']})
        self.assertEqual(issued.status_code,201,issued.json)
        reopened=self.client.post(self.base.replace('/preview','/'+str(issued.json['id'])+'/edit-preview'),json={})
        self.assertEqual(reopened.status_code,200,reopened.json)
        self.assertEqual(reopened.json['document']['amount_in_words'],'Custom amount wording')
        self.assertEqual(reopened.json['document']['delivery']['consignee_text'],response.json['document']['delivery']['consignee_text'])