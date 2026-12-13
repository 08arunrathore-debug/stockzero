"""Run the full unittest suite and retain explicit failures/skips for CI."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import sys
import time
import unittest


def run_suite(suite, output, *, stream=None):
    started=time.perf_counter()
    result=unittest.TextTestRunner(stream=stream or sys.stderr,verbosity=1).run(suite)
    nonpassing={getattr(test,'test_case',test).id() for entries in (result.failures,result.errors,result.skipped,result.expectedFailures) for test,_ in entries}
    nonpassing.update(test.id() for test in result.unexpectedSuccesses)
    report={'schema_version':'1.0','recorded_at':datetime.now(timezone.utc).isoformat(),
        'platform':platform.platform(),'python':platform.python_version(),
        'tests_run':result.testsRun,'passed':result.testsRun-len(nonpassing),
        'failures':[{'test':test.id(),'traceback':trace} for test,trace in result.failures],
        'errors':[{'test':test.id(),'traceback':trace} for test,trace in result.errors],
        'skipped':[{'test':test.id(),'reason':reason} for test,reason in result.skipped],
        'expected_failures':[test.id() for test,_ in result.expectedFailures],
        'unexpected_successes':[test.id() for test in result.unexpectedSuccesses],
        'successful':result.wasSuccessful(),'wall_seconds':time.perf_counter()-started}
    output=Path(output);output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=Path('output/ci_phase2/tests.json'))
    args=parser.parse_args()
    root=Path(__file__).resolve().parents[1]
    sys.path.insert(0,str(root))
    report=run_suite(unittest.defaultTestLoader.discover(str(root/'tests')),args.output)
    print(json.dumps({k:report[k] for k in ('tests_run','passed','successful','wall_seconds')}))
    return 0 if report['successful'] and report['tests_run'] else 1


if __name__=='__main__':raise SystemExit(main())
