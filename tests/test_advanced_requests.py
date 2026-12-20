import unittest
from stockzero.advanced_requests import run_advanced_request
class AdvancedRequestTests(unittest.TestCase):
    def test_version_and_unknown_kind_are_rejected(self):
        for request in [{},{'schema_version':'1.0','kind':'unknown','parameters':{}}]:
            with self.assertRaises(ValueError):run_advanced_request(request)
    def test_transfer_json_contract_preserves_currency_and_unique_stock(self):
        request={'schema_version':'1.0','kind':'transfers','parameters':{
          'stock':[dict(sku_id='S',location_id='A',quantity=10)],
          'needs':[dict(sku_id='S',location_id='B',quantity=4)],
          'lanes':[dict(sku_id='S',from_location='A',to_location='B',lead_days=2,unit_cost=3,capacity=8)],
          'as_of':'2026-01-01','currency':'INR','confirmed':True}}
        result=run_advanced_request(request)
        self.assertEqual(result['proposals'][0]['cost'],'12')
        self.assertEqual(result['proposals'][0]['currency'],'INR')
        self.assertEqual(result['remaining_excess'][0]['quantity'],6)
        request['parameters']['stock']*=2
        with self.assertRaises(ValueError):run_advanced_request(request)
