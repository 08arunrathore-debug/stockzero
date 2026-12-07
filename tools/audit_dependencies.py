"""Explicit maintenance tool querying OSV, including upstream CPU Torch version.

No business data or local paths are transmitted: queries contain only public
package names and versions. An unavailable advisory service fails the check.
"""
import argparse
from datetime import datetime, timezone
from importlib import metadata
import json
from pathlib import Path
import sys
import urllib.request

from packaging.utils import canonicalize_name
from packaging.version import Version

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from stockzero.storage import write_json

API = 'https://api.osv.dev/v1/querybatch'


def locked_packages(paths):
    packages = {}
    for path in paths:
        for line in Path(path).read_text(encoding='utf-8').splitlines():
            line = line.split('#', 1)[0].strip()
            if not line or line.startswith('-r '):
                continue
            if '==' not in line:
                raise ValueError('Security audit requires exact locked requirements')
            name, version = line.split('==', 1)
            key = canonicalize_name(name)
            if key in packages and packages[key] != version:
                raise ValueError('Conflicting locked package: ' + key)
            packages[key] = version
    return packages


def audit(packages, query=None):
    queries = []
    identities = []
    for name, version in sorted(packages.items()):
        # CPU local build tags are absent from many indexes. Query both the
        # installed distribution and its upstream PEP 440 public version.
        public = Version(version).public
        for target in dict.fromkeys((version, public)):
            identities.append((name, version, target))
            queries.append({'package': {'name': name, 'ecosystem': 'PyPI'}, 'version': target})
    payload = {'queries': queries}
    if query is None:
        request = urllib.request.Request(API, json.dumps(payload).encode(),
            headers={'Content-Type': 'application/json', 'User-Agent': 'StockZero-dependency-audit'})
        with urllib.request.urlopen(request, timeout=60) as response:
            answer = json.load(response)
    else:
        answer = query(payload)
    results = answer.get('results')
    if not isinstance(results, list) or len(results) != len(queries):
        raise ValueError('ADVISORY_RESPONSE_INCOMPLETE')
    rows = []
    for (name, installed, target), result in zip(identities, results):
        if not isinstance(result, dict) or result.get('error'):
            raise ValueError('ADVISORY_QUERY_FAILED: ' + name)
        try:
            actual = metadata.version(name)
        except metadata.PackageNotFoundError:
            actual = None
        rows.append({'package': name, 'locked_version': installed, 'installed_version': actual,
            'queried_version': target, 'advisories': [v['id'] for v in result.get('vulns', [])],
            'continuation': result.get('next_page_token'),
            'coverage': 'upstream public version' if target != installed else 'exact distribution version'})
    if any(r['continuation'] for r in rows):
        raise ValueError('ADVISORY_PAGINATION_UNRESOLVED')
    return {'recorded_at': datetime.now(timezone.utc).isoformat(), 'source': API,
        'packages': rows, 'queried_packages': len(packages), 'queries': len(rows),
        'known_advisory_ids': sorted({v for r in rows for v in r['advisories']}),
        'limitations': ['A zero-match response is not proof that a dependency has no vulnerabilities.',
            'Public-version queries cover indexed upstream advisories, not independent CPU build provenance or binary analysis.',
            'Only exact entries in the supplied lockfiles are queried; platform-specific installation is a separate check.']}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--lock', action='append', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        report = audit(locked_packages(args.lock or [ROOT / 'requirements-lock.txt']))
    except Exception as exc:
        write_json(args.output, {'status': 'UNAVAILABLE', 'reason': type(exc).__name__ + ': ' + str(exc)})
        print('Dependency advisory audit unavailable: ' + str(exc), file=sys.stderr)
        return 2
    report['status'] = 'KNOWN_ADVISORIES' if report['known_advisory_ids'] else 'NO_INDEXED_MATCHES'
    write_json(args.output, report)
    print(report['status'], report['queried_packages'], 'packages,', report['queries'], 'queries')
    return 1 if report['known_advisory_ids'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
