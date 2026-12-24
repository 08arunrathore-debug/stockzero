"""Serializable contracts. Quantities are integer base quanta; money is Decimal."""
from dataclasses import asdict, dataclass, field, is_dataclass
from datetime import date, datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from functools import lru_cache
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re

TABLES = ('products', 'locations', 'sales_events', 'demand_periods',
          'inventory_snapshots', 'suppliers', 'supplier_items',
          'purchase_order_lines', 'receipts', 'customer_commitments',
          'inventory_movements', 'availability', 'economics', 'planning_policies')


def series_key(sku,location):
    """Escape separators so distinct product/location pairs cannot collide."""
    return '|'.join(str(v).replace('\\','\\\\').replace('|','\\|') for v in (sku,location))


def currency_code(value):
    result=str(value).strip().upper()
    if not re.fullmatch('[A-Z]{3}',result):raise ValueError('Currency must be three ASCII letters')
    return result


def decimal(value, name='value', *, nonnegative=True):
    if isinstance(value, bool) or value is None:
        raise ValueError(f'{name} must be a finite decimal')
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f'{name} must be a finite decimal') from exc
    if not result.is_finite() or (nonnegative and result < 0):
        raise ValueError(f'{name} must be finite' + (' and nonnegative' if nonnegative else ''))
    return result


def quanta(value, name='quantity', *, positive=False):
    result = decimal(value, name)
    if result != result.to_integral_value() or (positive and result == 0) or result > 10**15:
        raise ValueError(f'{name} must be integer base quanta in the supported range')
    return int(result)


@lru_cache(maxsize=8192)
def _iso_timestamp(value):
    try:result=datetime.fromisoformat(value.replace('Z','+00:00'))
    except (ValueError,TypeError) as exc:
        raise ValueError('Use an ISO date/time with a declared source timezone') from exc
    return result.replace(tzinfo=timezone.utc) if result.tzinfo is None else result.astimezone(timezone.utc)


def timestamp(value):
    # Canonical calendars repeat across SKUs and transactions. Cache only
    # immutable ISO strings; preserve datetime/date inputs and errors.
    if isinstance(value, datetime):
        result=value
    elif isinstance(value, date):
        result=datetime.combine(value,datetime.min.time())
    else:
        return _iso_timestamp(str(value))
    return result.replace(tzinfo=timezone.utc) if result.tzinfo is None else result.astimezone(timezone.utc)


@lru_cache(maxsize=8192)
def native_period_end(start, frequency, zone='UTC'):
    """Advance one native business-time bucket, including DST transitions."""
    local=timestamp(start).astimezone(ZoneInfo(zone))
    if frequency=='D':end=local+timedelta(days=1)
    elif frequency=='W':end=local+timedelta(days=7)
    elif frequency=='MS':
        if local.day!=1:raise ValueError('Monthly periods must begin on the first day')
        end=local.replace(year=local.year+(local.month==12),month=local.month%12+1)
    else:raise ValueError('Unknown native frequency')
    return timestamp(end)


def serialize(value):
    if is_dataclass(value):
        value = asdict(value)
    if isinstance(value, dict):
        return {str(k): serialize(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [serialize(v) for v in value]
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, float):
        import math
        if not math.isfinite(value):
            raise ValueError('JSON cannot contain non-finite numbers')
    return value


@dataclass
class Issue:
    severity: str
    code: str
    message: str
    table: str = ''
    source_ref: str = ''
    sku_id: str = ''
    location_id: str = ''
    field: str = ''
    source_name: str = ''
    sheet: str = ''
    row: int | None = None
    column: str = ''


@dataclass
class QualityReport:
    mode: str
    as_of: str
    issues: list = field(default_factory=list)
    capabilities: dict = field(default_factory=dict)
    schema_version: str = '2.0'

    @property
    def valid(self):
        return not any(i.severity == 'ERROR' for i in self.issues)


@dataclass
class CanonicalDataset:
    tables: dict = field(default_factory=dict)
    provenance: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    assumptions: list = field(default_factory=list)
    schema_version: str = '2.0'

    def __post_init__(self):
        if self.schema_version != '2.0' or not isinstance(self.tables,dict) or set(self.tables) - set(TABLES):
            raise ValueError('Unsupported schema version or canonical table')
        if any(not isinstance(value,list) for value in (self.provenance,self.warnings,self.assumptions)):
            raise ValueError('Provenance, warnings and assumptions must be lists')
        for name in TABLES:
            self.tables.setdefault(name, [])
            if not isinstance(self.tables[name], list) or any(not isinstance(row, dict) for row in self.tables[name]):
                raise ValueError(f'{name} must contain record objects')

    def __getitem__(self, name):
        return self.tables[name]

    @property
    def run_id(self):
        return hashlib.sha256(json.dumps(serialize(self), sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()[:24]

    def to_dict(self):
        return serialize(self)

    @classmethod
    def from_dict(cls, value):
        if not isinstance(value,dict):raise ValueError('Canonical dataset must be an object')
        try:return cls(**value)
        except TypeError as exc:raise ValueError('Unsupported canonical dataset fields') from exc
