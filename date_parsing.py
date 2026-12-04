"""Parse weekly workbook dates without guessing an ambiguous day/month order.

Excel date cells and ISO-formatted text work in every mode. Other supported
text dates use a four-digit year and the selected day/month order. Auto mode
accepts a non-ISO text date only when its day and month are unambiguous.
"""
from datetime import date, datetime
import re

import pandas as pd

DATE_FORMATS = ('auto', 'iso', 'dmy', 'mdy')
_ISO = re.compile(r'^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?)?$')
_LOCAL = re.compile(r'^(\d{1,2})([./-])(\d{1,2})\2(\d{4})$')


def parse_week_date(value, date_format='auto'):
    """Return a timezone-naive Timestamp or raise a helpful ValueError.

    ``dmy`` and ``mdy`` explicitly interpret local numeric text. ``iso``
    accepts only ISO text. Date/datetime values from Excel are always accepted
    because their day and month are already encoded, not ambiguous strings.
    Numeric Excel serials are deliberately not guessed as dates.
    """
    if date_format not in DATE_FORMATS:
        raise ValueError(f"Unsupported date format {date_format!r}; choose auto, iso, dmy, or mdy")
    if isinstance(value, (datetime, date)) and not pd.isna(value):
        result = pd.Timestamp(value)
    elif isinstance(value, str):
        text = value.strip()
        if _ISO.fullmatch(text):
            try:
                result = pd.Timestamp(datetime.fromisoformat(text))
            except ValueError as exc:
                raise ValueError(f'Invalid ISO date {text!r}') from exc
        else:
            match = _LOCAL.fullmatch(text)
            if not match or date_format == 'iso':
                raise ValueError(f'Unsupported date {text!r}; use YYYY-MM-DD or a selected day/month format')
            first, second, year = int(match[1]), int(match[3]), int(match[4])
            if date_format == 'auto':
                if first <= 12 and second <= 12:
                    raise ValueError(f'Ambiguous date {text!r}; explicitly choose day/month/year or month/day/year')
                order = 'dmy' if first > 12 else 'mdy'
            else:
                order = date_format
            day, month = (first, second) if order == 'dmy' else (second, first)
            try:
                result = pd.Timestamp(year=year, month=month, day=day)
            except ValueError as exc:
                raise ValueError(f'Invalid {order.upper()} date {text!r}') from exc
    else:
        raise ValueError(f'Invalid or missing date {value!r}; use a real Excel date or YYYY-MM-DD')
    if result.tzinfo is not None:
        raise ValueError('Timezone-aware dates are not supported; provide local weekly dates without a timezone')
    return result
