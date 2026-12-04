import unittest
from datetime import date, datetime, timezone

import pandas as pd

from date_parsing import parse_week_date


class DateParsingTests(unittest.TestCase):
    def test_excel_dates_and_iso_work_in_every_mode(self):
        for mode in ('auto', 'iso', 'dmy', 'mdy'):
            for value in (date(2024, 5, 4), datetime(2024, 5, 4), '2024-05-04', '2024-05-04T00:00:00'):
                with self.subTest(mode=mode, value=value):
                    self.assertEqual(parse_week_date(value, mode), pd.Timestamp('2024-05-04'))

    def test_auto_rejects_ambiguous_text(self):
        for value in ('04/05/2024', '1-1-2024', ' 05.04.2024 '):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'Ambiguous date'):
                parse_week_date(value)

    def test_explicit_day_month_order(self):
        self.assertEqual(parse_week_date('04/05/2024', 'dmy'), pd.Timestamp('2024-05-04'))
        self.assertEqual(parse_week_date('04/05/2024', 'mdy'), pd.Timestamp('2024-04-05'))
        self.assertEqual(parse_week_date('13.05.2024', 'dmy'), pd.Timestamp('2024-05-13'))
        self.assertEqual(parse_week_date('05-13-2024', 'mdy'), pd.Timestamp('2024-05-13'))

    def test_auto_accepts_unambiguous_local_numeric_dates(self):
        self.assertEqual(parse_week_date('13/05/2024'), pd.Timestamp('2024-05-13'))
        self.assertEqual(parse_week_date('05/13/2024'), pd.Timestamp('2024-05-13'))

    def test_invalid_or_unsupported_values_are_rejected(self):
        for value in (None, pd.NaT, float('nan'), 45000, '2024/05/04', '31/02/2024', '2024-02-31', 'bad'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_week_date(value)
        with self.assertRaises(ValueError):
            parse_week_date('13/05/2024', 'iso')
        with self.assertRaises(ValueError):
            parse_week_date('04/05/2024', 'unknown')
        with self.assertRaisesRegex(ValueError, 'Timezone-aware'):
            parse_week_date(datetime(2024, 5, 4, tzinfo=timezone.utc))


if __name__ == '__main__':
    unittest.main()
