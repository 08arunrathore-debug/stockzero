import socket
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from stockzero.offline import local_processing
from stockzero.worker import run
from tools.audit_dependencies import audit
from stockzero.storage import parse_json,read_json,write_json
from tests.test_phase2_planning import fixture, ORIGIN


class OfflineSecurityTests(unittest.TestCase):
    def test_oversized_json_cannot_replace_a_readable_saved_record(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'record.json';write_json(path,{'old':1})
            with self.assertRaisesRegex(ValueError,'JSON_RESOURCE_LIMIT'):
                write_json(path,{'large':'x'*100},maximum=24)
            self.assertEqual(read_json(path),{'old':1})
            self.assertEqual(list(Path(folder).iterdir()),[path])

    def test_gui_json_cannot_override_duplicate_keys_or_nonfinite_values(self):
        for text in ('{"budgets":{"INR":10,"INR":1000}}','{"x":NaN}','{"x":Infinity}'):
            with self.assertRaisesRegex(ValueError,'DUPLICATE|NON_FINITE'):
                parse_json(text)
        with self.assertRaisesRegex(ValueError,'RESOURCE_LIMIT'):
            parse_json('"€€"',maximum=4)
        self.assertEqual(parse_json(b'{"budget":0,"missing":null}'), {'budget':0,'missing':None})

    def test_dns_tcp_and_udp_blocked_inside_processing(self):
        with local_processing():
            with self.assertRaisesRegex(OSError, 'OFFLINE_NETWORK_BLOCKED'):
                socket.getaddrinfo('example.com', 443)
            with socket.socket() as sock:
                with self.assertRaisesRegex(OSError, 'OFFLINE_NETWORK_BLOCKED'):
                    sock.connect(('127.0.0.1', 9))
                with self.assertRaisesRegex(OSError, 'OFFLINE_NETWORK_BLOCKED'):
                    sock.connect_ex(('127.0.0.1', 9))
            with socket.socket(type=socket.SOCK_DGRAM) as sock:
                with self.assertRaisesRegex(OSError, 'OFFLINE_NETWORK_BLOCKED'):
                    sock.sendto(b'test', ('127.0.0.1', 9))

    def test_guard_restored_and_worker_never_networks(self):
        original = socket.getaddrinfo
        data = fixture()
        value = run({'action':'forecast','payload':{'dataset':data.to_dict(),
            'horizon':4,'config':{},'as_of':ORIGIN}})
        self.assertEqual(value['series'][0]['status'], 'FORECAST')
        self.assertIs(socket.getaddrinfo, original)
        with patch('stockzero.worker.forecast', side_effect=lambda *a: socket.getaddrinfo('example.com', 443)):
            with self.assertRaisesRegex(OSError, 'OFFLINE_NETWORK_BLOCKED'):
                run({'action':'forecast','payload':{'dataset':data.to_dict(),
                    'horizon':4,'config':{},'as_of':ORIGIN}})

    def test_cpu_distribution_and_upstream_version_both_audited(self):
        seen = []
        def service(payload):
            seen.extend(payload['queries'])
            return {'results':[{}, {'vulns':[{'id':'TEST-UPSTREAM-ADVISORY'}]}]}
        report = audit({'torch':'2.15.0+cpu'}, service)
        self.assertEqual([q['version'] for q in seen], ['2.15.0+cpu','2.15.0'])
        self.assertEqual(report['known_advisory_ids'], ['TEST-UPSTREAM-ADVISORY'])
        with self.assertRaisesRegex(ValueError, 'INCOMPLETE'):
            audit({'torch':'2.15.0+cpu'}, lambda p: {'results':[{}]})


if __name__ == '__main__':
    unittest.main()
