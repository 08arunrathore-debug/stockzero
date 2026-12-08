"""Currency display settings; choosing a currency never converts amounts."""
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Currency:
    code: str
    symbol: str
    excel_format: str
    decimal_places: int = 2

    def console_symbol(self,encoding='utf-8'):
        """Keep workbook symbols intact while supporting legacy Windows pipes."""
        try:self.symbol.encode(encoding or 'utf-8')
        except UnicodeEncodeError:return self.code+' '
        return self.symbol


def _format_symbol(symbol: str, decimal_places: int = 2) -> str:
    # Excel quoted literals cannot safely contain a quote or control characters.
    if not symbol or len(symbol) > 12 or '"' in symbol or any(ord(ch) < 32 or ord(ch) == 127 for ch in symbol):
        raise ValueError('Currency symbol must be 1–12 printable characters without double quotes')
    spacing = ' ' if symbol[-1].isalnum() else ''
    decimals = '.00' if decimal_places else ''
    return f'"{symbol}{spacing}"#,##0{decimals}'


_SYMBOLS = {'USD':'$', 'INR':'₹', 'GBP':'£', 'EUR':'€', 'AED':'AED',
            'CAD':'C$', 'AUD':'A$', 'SGD':'S$', 'JPY':'¥'}
CURRENCY_CONFIG = {code: Currency(code, symbol, _format_symbol(symbol, 0 if code == 'JPY' else 2), 0 if code == 'JPY' else 2)
                   for code, symbol in _SYMBOLS.items()}


def resolve_currency(code: str, symbol: str | None = None) -> Currency:
    code = code.strip().upper()
    if not re.fullmatch(r'[A-Z]{3}', code):
        raise ValueError('Currency code must be exactly three ASCII letters')
    if symbol is None:
        if code not in CURRENCY_CONFIG:
            raise ValueError('Unknown currency code; provide a custom symbol')
        return CURRENCY_CONFIG[code]
    symbol = symbol.strip()
    return Currency(code, symbol, _format_symbol(symbol))
