"""Explainable mapping evidence and conservative reusable-profile drift checks."""
from copy import deepcopy
from datetime import date, datetime
from hashlib import sha256
import json

from stockzero.domain.schemas import serialize

PROFILE_VERSION = '2.1'
SEMANTIC_RULES = ('frequency', 'timezone', 'base_uom', 'quantity_scale', 'quantity_factor',
    'quantity_factors', 'uom_conversions', 'price_basis', 'date_format', 'datetime_format',
    'decimal_separator', 'thousands_separator', 'number_grouping', 'negative_parentheses', 'week_start', 'negative_quantity', 'event_types',
    'source_system', 'single_location_id', 'single_location_confirmed', 'sku_crosswalk',
    'hidden_rows', 'hidden_columns', 'include_hidden_sheets', 'complete_extract',
    'coverage_start', 'coverage_end', 'dst_fold', 'exclude_contains', 'allow_repeated_headers', 'ragged_csv')


def _hash(value):
    return sha256(json.dumps(serialize(value), sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _kind(value, rules):
    from .pipeline import parse_number, parse_date
    if value is None or value == '': return 'missing'
    if isinstance(value, bool): return 'boolean'
    if isinstance(value, (date, datetime)): return 'date'
    try: parse_number(value, rules); return 'numeric'
    except (ValueError, TypeError): pass
    try: parse_date(value, rules); return 'date'
    except (ValueError, TypeError): return 'text'


def profile_evidence(table, selection, rules=None):
    """Bounded, non-probabilistic evidence. No sales/stock values are retained."""
    from .pipeline import headers
    options = {**(rules or {}), **selection.get('rules', {})}
    data = table.get('rows', table.get('preview', []))
    names, left, right, first = headers({**table, 'rows': data}, selection)
    end = min(len(data), first + 100)
    if selection.get('range'):
        from openpyxl.utils.cell import range_boundaries
        end = min(end, range_boundaries(selection['range'])[3])
    columns = {}; units = {}
    for field, name in selection.get('columns', {}).items():
        if name not in names: raise ValueError('Mapped column not present in selected table: ' + name)
        position = names.index(name) + left
        values = [row[position] if position < len(row) else None for row in data[first:end]]
        counts = {}
        for value in values:
            kind = _kind(value, options); counts[kind] = counts.get(kind, 0) + 1
        nonempty = sum(n for kind, n in counts.items() if kind != 'missing')
        columns[field] = {'source_column': name, 'types': sorted(kind for kind in counts if kind != 'missing'),
            'dominant_type': max((kind for kind in counts if kind != 'missing'), key=lambda kind: counts[kind], default='unknown'),
            'sample_nonempty': nonempty}
        if field in ('uom', 'base_uom', 'purchase_uom', 'currency', 'price_basis', 'lead_unit', 'stock_basis', 'event_type','business_timezone','timezone','frequency','week_start'):
            units[field] = sorted({str(v) for v in values if v not in (None, '')})
    for field, value in selection.get('defaults', {}).items():
        if field in ('uom', 'base_uom', 'purchase_uom', 'currency', 'price_basis', 'lead_unit', 'stock_basis', 'event_type','business_timezone','timezone','frequency','week_start'):
            units[field] = [str(value)] if value is not None else []
    start = int(selection.get('header_row', 1)) - 1
    count = int(selection.get('header_rows', 1))
    structure = {'headers': names, 'header_row': start + 1, 'header_rows': count,
        'range': selection.get('range'), 'layout': selection.get('layout', 'long'),
        'period_columns': selection.get('period_columns', {}), 'transforms': selection.get('transforms', {}),
        'merged_ranges': table.get('merged_ranges', []), 'hidden_sheet': table.get('hidden', False),
        'hidden_columns': table.get('hidden_columns', []), 'hidden_rows':table.get('hidden_rows', []),
        'raw_headers': [row[left:right] for row in data[start:start+count]]}
    return {'evidence_version': PROFILE_VERSION, 'structure_fingerprint': _hash(structure),
        'columns': columns, 'unit_currency_evidence': units,
        'semantic_rules_fingerprint': _hash({key: options[key] for key in SEMANTIC_RULES if key in options}),
        'note': 'Header/type/unit heuristics require review; matching evidence does not prove unchanged business semantics.'}


def bind_profile_evidence(table, selection, rules=None):
    """Create a reusable profile selection only after operator mapping confirmation."""
    result = deepcopy(selection)
    result['profile_version'] = PROFILE_VERSION
    result['compatibility_evidence'] = profile_evidence(table, selection, rules)
    return result


def profile_drift(table, selection, rules=None):
    previous = selection.get('compatibility_evidence')
    version = selection.get('profile_version', '2.0')
    if version not in ('2.0', PROFILE_VERSION): raise ValueError('UNSUPPORTED_PROFILE_VERSION: review and migrate the saved mapping')
    if previous is None: return []  # Historical v2.0 header-only profiles remain usable with a visible warning.
    if previous.get('evidence_version') != PROFILE_VERSION:
        return ['evidence version requires migration']
    try: current = profile_evidence(table, selection, rules)
    except (ValueError,KeyError,IndexError) as exc:
        return ['table structure or mapped columns changed: '+str(exc)]
    failures = []
    if previous.get('structure_fingerprint') != current['structure_fingerprint']: failures.append('table structure or merged/hidden headers changed')
    if previous.get('semantic_rules_fingerprint') != current['semantic_rules_fingerprint']: failures.append('date, unit, location or currency interpretation rules changed')
    if previous.get('unit_currency_evidence') != current['unit_currency_evidence']: failures.append('mapped unit/currency/status meanings changed')
    for field, expected in previous.get('columns', {}).items():
        actual = current['columns'].get(field)
        if actual is None: failures.append(field + ': mapping disappeared'); continue
        if expected.get('dominant_type') != actual.get('dominant_type'):
            failures.append(field + ': dominant sample type changed (' + expected.get('dominant_type', 'unknown') + ' to ' + actual.get('dominant_type', 'unknown') + ')')
        elif set(actual.get('types', [])) - set(expected.get('types', [])):
            failures.append(field + ': new incompatible sample types require review')
    return failures


def migrate_profile(profile, inspection, rules=None, *, confirmed=False):
    """Rebind an explicitly reviewed recognized legacy mapping, never guess keys.

    The recognized legacy shape already has source_name/sheet/target/columns.
    Unknown older structures are rejected instead of inventing semantic aliases.
    """
    if confirmed is not True:
        raise ValueError('PROFILE_MIGRATION_REVIEW_REQUIRED: review columns, units, dates and completeness first')
    if not isinstance(profile, dict) or profile.get('schema_version', '2.0') not in ('1.0', '2.0'):
        raise ValueError('UNSUPPORTED_LEGACY_PROFILE_VERSION')
    if not isinstance(profile.get('tables'), list): raise ValueError('UNSUPPORTED_LEGACY_PROFILE_STRUCTURE: tables must be a list')
    available = {(table['source_name'], table['sheet']): table for table in inspection['tables']}
    result = deepcopy(profile); result['schema_version'] = '2.0'; result['profile_version'] = PROFILE_VERSION
    result['confirmed'] = True
    selections = []
    for selection in profile['tables']:
        if not isinstance(selection, dict) or not all(field in selection for field in ('source_name', 'sheet', 'target', 'columns')):
            raise ValueError('UNSUPPORTED_LEGACY_PROFILE_STRUCTURE: no automatic semantic key conversion')
        table = available.get((selection['source_name'], selection['sheet']))
        if table is None: raise ValueError('PROFILE_MIGRATION_SOURCE_REQUIRED: ' + selection['source_name'] + ' / ' + selection['sheet'])
        updated = bind_profile_evidence(table, selection, rules)
        updated['migrated_from_profile_version'] = selection.get('profile_version', profile.get('schema_version', '2.0'))
        updated.pop('profile_review_confirmed', None)
        # Replace the historical first-row hash only after explicit review.
        first = int(updated.get('header_row', 1)) - 1
        data = table.get('rows', table.get('preview', []))
        updated['schema_fingerprint'] = sha256(json.dumps(data[first], default=str).encode()).hexdigest()
        selections.append(updated)
    result['tables'] = selections
    return result
