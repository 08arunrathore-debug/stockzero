# Synthetic Phase 2 golden fixture

These files contain generated data, not customer records. All dates use UTC and all quantities are integer pieces. The origin is 7 December 2026.

Demand is eight pieces per week. Opening usable stock is ten pieces. The current order arrives after seven calendar days. The next review's order arrives after fourteen days. The existing PO has twenty ordered and eight already received; its twelve remaining pieces arrive at day fourteen and cannot cover demand before then. Therefore six additional pieces are needed and the twelve-piece pack makes the draft twelve. Price is six INR per purchase case of twelve, or 0.50 INR per base piece. The draft value is six INR. No customer commitments are present.

The CSV files and confirmed profile/rules are accepted inputs for both CLI and UI. The expected values are independent arithmetic checks, not model accuracy evidence.

Binary compatibility fixtures `Formate.xls` and `formula_test_sjmachin.xls` are unmodified public xlrd test samples from https://github.com/python-excel/xlrd/tree/master/tests/samples, downloaded 6 December 2026. The first verifies real BIFF dates and Unicode worksheets; the second intentionally contains cached Excel errors and must be rejected. Their redistribution notices are retained in [XLrd_LICENSE.txt](XLrd_LICENSE.txt). This product includes software developed by David Giffin <david@giffin.org>.
