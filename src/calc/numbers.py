"""Numbers, for every mode: reading them as typed, exactly ("2.5", "1e3", "1,234.5", "1/2", "-3/4",
"1 1/2"), and the size limits on whole numbers.

Convert and time mode read their numbers with parse_number, into exact Fractions (calc mode reads
its numbers with its own tokenizer, into Decimals).
"""

import math
import re
from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from typing import Final

from .errors import CalcError

# Python's own fast conversions between ints and decimal text (what str(int) uses when the 4,300-digit
# limit is lifted). str(Decimal(n)) and int(Decimal) take time that grows with the square of the length,
# in a single C call; these grow much more slowly: 100,000 digits take about 10 ms rather than 0.1-0.3 s.
# _pylong is part of CPython's standard library, but private, so there's a fallback.
_int_to_text: Callable[[int], str] | None
_text_to_int: Callable[[str], int] | None
try:
    import _pylong  # type: ignore[import-not-found]  # (there are no type stubs for it)

    _int_to_text, _text_to_int = _pylong.int_to_decimal_string, _pylong.int_from_string
except ImportError, AttributeError:  # pragma: no cover - another Python implementation
    _int_to_text = _text_to_int = None

# Whole numbers are only converted to or from Python ints up to this many digits. Converting takes
# time that grows with the square of the length (about 0.2 s at 100,000 digits, but minutes for
# 1E+9999999999), inside a single C call that even Ctrl+C can't stop. Larger whole Decimals are
# left as Decimals, and integer results that large are refused.
MAX_INT_DIGITS: Final = 100_000
MAX_INT_BITS: Final = math.ceil(MAX_INT_DIGITS / math.log10(2))

# A number without a sign: a mixed number ("1 1/2"), a simple fraction ("1/2"), or digits with
# optional grouping commas/underscores and an optional fraction or exponent.
UNSIGNED_NUMBER: Final = r'(?:\d+\s+\d+/\d+|\d+/\d+|(?:\d[\d,_]*(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)'

_MAX_EXPONENT: Final = 10_000  # 1e9999999999 would take forever to turn into an exact fraction

# digits grouped Python's way ("1_000") or with commas in threes ("1,234,567"), as calc mode accepts them
_INTEGER_PAT: Final = re.compile(r'[-+]?(?:\d{1,3}(?:,\d{3})+|\d+(?:_\d+)*)', flags=re.ASCII)

# str() refuses ints longer than this (Python's default int_max_str_digits)
_STR_DIGITS: Final = 4300


def whole_number(value: object) -> int | None:
    """`value` as an int when it's a whole number (a whole Decimal, Fraction or float, an int, or a bool),
    else None. Decimals too large to convert quickly (see MAX_INT_DIGITS) are None too."""
    match value:
        case bool() | int():
            return int(value)
        case Decimal():
            if value.is_finite() and value.adjusted() < MAX_INT_DIGITS and value == value.to_integral_value():
                return int_of_decimal(value)
            return None
        case Fraction():
            return value.numerator if value.denominator == 1 else None
        case float():
            return int(value) if math.isfinite(value) and value.is_integer() else None
    return None


def int_text(value: int) -> str:
    """str(value), for ints of any length: str() itself refuses ones over 4,300 digits."""
    if value.bit_length() < _STR_DIGITS * 3:  # under about 900 digits: certainly within the limit
        return str(value)
    if _int_to_text is not None:
        return _int_to_text(value)
    return str(Decimal(value))  # pragma: no cover - exact, with no exponent, at any length (but slower)


def decimal_of_int(value: int) -> Decimal:
    """Decimal(value), exactly, quickly at any length (Decimal(int) itself is slow for long ones)."""
    if value.bit_length() < _STR_DIGITS * 3:
        return Decimal(value)
    return Decimal(int_text(value))  # reading decimal text is quick at any length


def int_of_decimal(value: Decimal) -> int:
    """int(value) for a finite, whole Decimal, quickly at any length."""
    if value.adjusted() < _STR_DIGITS or _text_to_int is None:
        return int(value)
    magnitude = _text_to_int(format(value.copy_abs().to_integral_value(), 'f'))  # (it expects no sign)
    return -magnitude if value.is_signed() else magnitude


def parse_number(text: str) -> Fraction:
    """A number as typed, exactly: "2.5", "1e3", "1,234.5", "1/2", "-3/4", "1 1/2".

    Commas can only group the digits before a decimal point or exponent ("1,234.5"), in each half of
    a fraction ("1,000/3"); "1.2,3" or "1e1,0" isn't a number."""
    text = text.strip()
    if mixed := re.fullmatch(r'([-+]?)(\d+)\s+(\d+/\d+)', text):
        sign, whole, fraction = mixed.groups()
        value = parse_number(whole) + parse_number(fraction)
        return -value if sign == '-' else value
    for piece in text.split('/'):
        integer_part = re.split(r'[.eE]', piece, maxsplit=1)[0]
        rest = piece[len(integer_part) :]  # the decimals and exponent
        if integer_part not in ('', '+', '-') and not _INTEGER_PAT.fullmatch(integer_part):
            raise CalcError(f'Invalid digit grouping in "{text}": commas must separate groups of exactly 3 digits')
        if ',' in rest:
            raise CalcError(f'"{text}" is not a valid number: commas can only group the digits before a decimal point')
    plain = text.replace(',', '').replace('_', '')
    pieces = plain.split('/')
    if len(pieces) > 2:
        raise CalcError(f'"{text}" is not a valid number')
    try:
        parts = [Decimal(part) for part in pieces]
    except InvalidOperation:
        raise CalcError(f'"{text}" is not a valid number') from None
    if any(not part.is_finite() for part in parts):
        raise CalcError(f'"{text}" is not a valid number')
    if any(abs(part.adjusted()) > _MAX_EXPONENT for part in parts):
        raise CalcError(f'"{text}" is too large or too small to convert')
    try:
        # Fraction(Decimal) is exact, and has no limit on the number of digits (as int() would)
        value = Fraction(parts[0])
        return value / Fraction(parts[1]) if len(parts) == 2 else value
    except ZeroDivisionError:
        raise CalcError(f'"{text}" is not a valid number') from None
