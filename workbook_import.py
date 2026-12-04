"""Explicitly map source workbook columns to StockZero's input schema."""
from io import BytesIO
from itertools import chain

import openpyxl

SCHEMA = {
    'Sales_Export': ('Week_Date', 'SKU_Code', 'Units_Sold'),
    'SKU_Economics': ('SKU', 'Unit_Cost', 'Unit_Margin_Stockout_Cost',
                      'Weekly_Holding_Cost', 'Lead_Time_Weeks', 'On_Hand_Stock'),
}
OPTIONAL_FIELDS = {'Sales_Export': ('Stockout',), 'SKU_Economics': ('Open_Orders', 'Backorders')}


def read_workbook(data):
    """Load cached cell values; formulas without cached results remain missing."""
    return openpyxl.load_workbook(BytesIO(data), read_only=True, data_only=True)


def header_candidates(sheet, limit=20):
    """Return the first nonempty rows, retaining actual Excel column positions."""
    rows = []
    for n, row in enumerate(sheet.iter_rows(max_row=min(sheet.max_row, limit), values_only=True), 1):
        values = {i: str(value).strip() for i, value in enumerate(row, 1)
                  if value is not None and str(value).strip()}
        if values:
            rows.append((n, values))
    return rows


def default_header(candidates, required):
    """Preselect only exact header matches, never infer semantic equivalence."""
    if not candidates:
        return None
    expected = {name.casefold() for name in required}
    best = max(candidates, key=lambda item: len(expected.intersection(
        name.casefold() for name in item[1].values())))
    return best[0] if expected.intersection(name.casefold() for name in best[1].values()) else None


def exact_column(headers, required):
    matches = [idx for idx, name in headers.items() if name.casefold() == required.casefold()]
    return matches[0] if len(matches) == 1 else None


def mapped_workbook(data, mappings):
    """Produce a canonical workbook from explicit column indexes, preserving cell values.

    A mapping has a sheet, 1-based header_row, and dict of required field to
    1-based column number. Rows containing no mapped values are skipped; partial
    rows remain so the engine can reject incomplete data.
    """
    source = read_workbook(data)
    try:
        prepared = []
        for target_name, required in SCHEMA.items():
            mapping = mappings[target_name]
            sheet_name = mapping['sheet']
            row_number = mapping['header_row']
            columns = mapping['columns']
            optional = OPTIONAL_FIELDS.get(target_name, ())
            selected_optional = [field for field in optional if columns.get(field) is not None]
            if target_name == 'SKU_Economics' and selected_optional and len(selected_optional) != len(optional):
                raise ValueError('Map both Open_Orders and Backorders, or omit both.')
            fields = tuple(required) + tuple(selected_optional)
            if sheet_name not in source.sheetnames:
                raise ValueError(f'Sheet {sheet_name!r} is no longer available.')
            if not isinstance(row_number, int) or row_number < 1:
                raise ValueError('Select a valid header row.')
            indices = [columns.get(field) for field in fields]
            if any(not isinstance(index, int) or index < 1 for index in indices):
                raise ValueError(f'Map every required column for {target_name}.')
            if len(set(indices)) != len(indices):
                raise ValueError(f'Each field in {target_name} must use a different source column.')
            source_sheet = source[sheet_name]
            if row_number > source_sheet.max_row or max(indices) > source_sheet.max_column:
                raise ValueError(f'Mapping outside the bounds of {sheet_name}.')

            def mapped_rows(sheet, header_row, selected_indices):
                for row in sheet.iter_rows(min_row=header_row + 1, values_only=True):
                    values = [row[index - 1] if index <= len(row) else None for index in selected_indices]
                    if any(value is not None and (not isinstance(value, str) or value.strip()) for value in values):
                        yield values

            rows = mapped_rows(source_sheet, row_number, indices)
            first = next(rows, None)
            if first is None:
                raise ValueError(f'No data rows found for {target_name} below the selected header.')
            prepared.append((target_name, fields, first, rows))
        target = openpyxl.Workbook(write_only=True)
        for name, fields, first, rows in prepared:
            sheet = target.create_sheet(name)
            sheet.append(list(fields))
            for values in chain([first], rows):
                sheet.append(values)
        output = BytesIO()
        target.save(output)
        return output.getvalue()
    finally:
        source.close()
