from copy import deepcopy
import unittest
from stockzero.forecasting.evidence import coverage_evidence


def evaluation(n=100,alpha=.9):
    return {'partition':'final_test','detail':[{'sku_id':'A','location_id':'L','origin':str(i),'horizon':4,'alpha':alpha,'method':'empirical','actual_recorded_sales':i%10,'target':8,'independent_replicate_id':str(i)} for i in range(n)]}


class CoverageEvidenceTests(unittest.TestCase):
    def test_dependent_real_labels_do_not_get_binomial_intervals(self):
        r=coverage_evidence(evaluation())['groups'][0]
        self.assertEqual(r['actual_coverage'],.9);self.assertIsNone(r['confidence_interval'])
        self.assertEqual(r['support_status'],'INSUFFICIENT_INDEPENDENT_TAIL_EVIDENCE')

    def test_independent_wilson_reference_and_tail_support(self):
        r=coverage_evidence(evaluation(1000),independent_replicates_confirmed=True)['groups'][0]
        self.assertAlmostEqual(r['confidence_interval']['lower'],.879848,places=5)
        self.assertAlmostEqual(r['confidence_interval']['upper'],.91709,places=4)
        self.assertEqual(r['support_status'],'SUFFICIENT_DESCRIPTIVE_TAIL_COUNT')
        self.assertEqual(r['calibration_status'],'NOT_ESTABLISHED')
        self.assertFalse(r['coverage_guarantee'])

    def test_duplicate_or_undeclared_replicates_cannot_fake_evidence(self):
        e=evaluation();e['detail'][1]['independent_replicate_id']='0'
        with self.assertRaisesRegex(ValueError,'UNIQUE'):coverage_evidence(e,independent_replicates_confirmed=True)
        e=evaluation();e['detail'].append(deepcopy(e['detail'][0]))
        with self.assertRaisesRegex(ValueError,'DUPLICATE'):coverage_evidence(e)

    def test_nominal_tail_boundary_and_cli_report(self):
        import json,tempfile
        from pathlib import Path
        from stockzero.cli import main
        report=coverage_evidence(evaluation(200),independent_replicates_confirmed=True)
        self.assertEqual(report['groups'][0]['support_status'],'SUFFICIENT_DESCRIPTIVE_TAIL_COUNT')
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'evaluation.json';target=Path(folder)/'report.json'
            source.write_text(json.dumps(evaluation()))
            self.assertEqual(main(['uncertainty-report',str(source),'--output',str(target)]),0)
            saved=json.loads(target.read_text());self.assertIsNone(saved['groups'][0]['confidence_interval'])
