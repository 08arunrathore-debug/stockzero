import io
import json
from pathlib import Path
import tempfile
import unittest
from tools.run_test_suite import run_suite


class CIRunnerTests(unittest.TestCase):
    def test_pass_skip_and_expected_failure_are_distinct(self):
        class Fixture(unittest.TestCase):
            def test_pass(self):self.assertTrue(True)
            @unittest.skip('requires a customer-owned environment')
            def test_skip(self):pass
            @unittest.expectedFailure
            def test_expected(self):self.fail('known fixture')
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'tests.json'
            result=run_suite(unittest.defaultTestLoader.loadTestsFromTestCase(Fixture),path,stream=io.StringIO())
            self.assertEqual((result['tests_run'],result['passed']),(3,1))
            self.assertEqual(result['skipped'][0]['reason'],'requires a customer-owned environment')
            self.assertTrue(result['successful']);self.assertEqual(json.loads(path.read_text()),result)

    def test_errors_failures_and_unexpected_success_cannot_pass(self):
        class Fixture(unittest.TestCase):
            def test_failure(self):self.fail('intentional assertion')
            def test_error(self):raise ValueError('intentional error')
            @unittest.expectedFailure
            def test_unexpected(self):pass
        with tempfile.TemporaryDirectory() as folder:
            result=run_suite(unittest.defaultTestLoader.loadTestsFromTestCase(Fixture),Path(folder)/'tests.json',stream=io.StringIO())
            self.assertFalse(result['successful']);self.assertEqual(result['passed'],0)
            self.assertEqual((len(result['failures']),len(result['errors']),len(result['unexpected_successes'])),(1,1,1))

    def test_multiple_failed_subtests_do_not_create_negative_pass_count(self):
        class Fixture(unittest.TestCase):
            def test_subtests(self):
                for value in (1,2):
                    with self.subTest(value=value):self.assertEqual(value,0)
        with tempfile.TemporaryDirectory() as folder:
            result=run_suite(unittest.defaultTestLoader.loadTestsFromTestCase(Fixture),Path(folder)/'tests.json',stream=io.StringIO())
            self.assertEqual((result['tests_run'],result['passed']),(1,0))
            self.assertEqual(len(result['failures']),2);self.assertFalse(result['successful'])
