import unittest
from stockzero.shadow import shadow_cycle,REQUIRED_CONFIRMATIONS
class ShadowCycleTests(unittest.TestCase):
    def params(self):
        return dict(pilot_id='PSEUDO_001',plan_id='plan_hash',dataset_id='data_hash',forecast_id='forecast_hash',
          created_at='2026-01-01',comparison_at='2026-01-08',confirmations={k:True for k in REQUIRED_CONFIRMATIONS},
          recommended=[],actual=[],reviewer_id='BUYER_01')
    def test_pending_is_not_customer_acceptance(self):
        result=shadow_cycle(**self.params());self.assertEqual(result['acceptance'],'PENDING')
        self.assertFalse(result['customer_savings_verified'])
    def test_acceptance_requires_actual_source_and_scope(self):
        params=self.params();params.update(acceptance='ACCEPTED_SCOPE',notes='Only purchase quantities reviewed')
        with self.assertRaises(ValueError):shadow_cycle(**params)
        params['actual']=[dict(sku_id='S',location_id='L',supplier_id='V',source_id='source_001',ordered_at='2026-01-02',quantity=4,cost=8,currency='INR')]
        result=shadow_cycle(**params);self.assertEqual(result['acceptance'],'ACCEPTED_SCOPE')
        self.assertFalse(result['customer_savings_verified'])
        params['actual'][0]['ordered_at']='2026-01-09'
        with self.assertRaises(ValueError):shadow_cycle(**params)
    def test_local_shadow_records_survive_private_backup_restore(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from stockzero.storage import LocalStore
        from stockzero.backup import backup_store,restore_store
        with TemporaryDirectory() as folder:
            store=LocalStore(Path(folder)/'source');record=shadow_cycle(**self.params())
            store.save('shadow_cycles',record['record_id'],record)
            target=Path(folder)/'restored';restore_store(backup_store(store),target)
            self.assertEqual(LocalStore(target).load('shadow_cycles',record['record_id']),record)

    def test_actuals_cannot_be_claimed_at_future_comparison_date(self):
        params=self.params();params['comparison_at']='2999-01-01'
        params['actual']=[dict(sku_id='S',location_id='L',supplier_id='V',source_id='source_001',ordered_at='2026-01-02',quantity=4,cost=8,currency='INR')]
        with self.assertRaises(ValueError):shadow_cycle(**params)
