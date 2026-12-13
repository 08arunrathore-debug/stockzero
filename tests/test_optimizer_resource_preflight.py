from unittest.mock import patch
import unittest
from stockzero.replenishment.optimizer import _prepare


class OptimizerResourcePreflightTests(unittest.TestCase):
    def item(self,candidates):return {'key':'A','rule':{'supplier_id':'S','confirmed':True,'pack_size':1,'unit_price':'1','currency':'INR'},'candidates':candidates}
    def test_known_oversized_candidate_list_fails_before_quantity_work(self):
        rows=[{'quantity':i,'score':i} for i in range(5001)]
        with patch('stockzero.replenishment.optimizer.constrain_order',side_effect=AssertionError('should not validate oversized input')):
            with self.assertRaisesRegex(ValueError,'RESOURCE_LIMIT'):_prepare([self.item(rows)])
    def test_exact_boundary_still_accepts_candidates(self):
        rows=[{'quantity':i,'score':i} for i in range(5000)]
        self.assertEqual(len(_prepare([self.item(rows)])[0]['candidates']),5000)
