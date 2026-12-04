import unittest
from tools.evaluate_prior_selection import choose_policy

class SelectionTests(unittest.TestCase):
    def test_model_only_when_prior_cost_lower(self):
        self.assertEqual(choose_policy({'model':9,'baseline':10},160,8)[0],'model')
        self.assertEqual(choose_policy({'model':10,'baseline':10},160,8)[0],'baseline')
        self.assertEqual(choose_policy({'model':11,'baseline':10},160,8)[0],'baseline')
    def test_too_little_prior_data_defaults_to_baseline(self):
        self.assertEqual(choose_policy({'model':1,'baseline':100},79,8)[0],'baseline')
        self.assertEqual(choose_policy({'model':1,'baseline':100},160,3)[0],'baseline')

if __name__ == '__main__': unittest.main()
