"""How numbers are shown, in every mode.

One formatter for all of calc's numbers (Decimals, ints, floats and the Fractions that convert
and time mode work in), so the display settings behave the same everywhere:

    places N     at most N decimals (rounded half-up, for display only); "places N fixed": exactly N
    commas       digit grouping
    format       calc mode's bin/hex/eng display, with zero-padding
    width N      negative numbers in hex and binary as an N-bit register holds them

and the one-off display requests any line can end with ("... as fraction 16", "as / 16 reduce", "as hex 8"),
which change how one result is shown without changing a setting. Nothing here changes a value.
"""

import math
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, localcontext
from fractions import Fraction
from typing import Final, Literal

from .errors import CalcError
from .numbers import MAX_INT_DIGITS, decimal_of_int, int_text, whole_number
from .settings import MAX_PAD, Settings

type Number = Decimal | int | float | Fraction
type RequestKind = Literal['fraction', 'hex', 'bin', 'dec', 'eng', 'sci', 'percent']

MAX_DENOMINATOR: Final = 1000  # for "as fraction" without a denominator

_NUMBER_TEXT_PAT: Final = re.compile(r'(-?)(\d*)(.*)', flags=re.ASCII | re.DOTALL)

# Engineering display: powers of 1000 and their SI prefixes. Micro is "u" so that a copied result
# can be typed back in with metric suffixes.
ENGINEERING_PREFIXES: Final[dict[int, str]] = {
    24: 'Y',
    21: 'Z',
    18: 'E',
    15: 'P',
    12: 'T',
    9: 'G',
    6: 'M',
    3: 'k',
    0: '',
    -3: 'm',
    -6: 'u',
    -9: 'n',
    -12: 'p',
    -15: 'f',
    -18: 'a',
    -21: 'z',
    -24: 'y',
}


# ----------------------------------------------------------------------------------------------
# One-off display requests: "... as fraction", "in hex 8"
# ----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Request:
    """How to show one result, instead of the usual way."""

    kind: RequestKind
    size: int | None = None  # fraction: the denominator; hex and bin: digits to pad to
    # fraction with a denominator: reduce the result ("as fraction 16 reduce": 8/16 shows as 1/2). Without one, a
    # fraction is always reduced.
    reduce: bool = False

    def __str__(self) -> str:
        size = f' {self.size}' if self.size is not None else ''
        kind = '%' if self.kind == 'percent' else self.kind
        return f'as {kind}{size}' + (' reduced' if self.reduce and self.size is not None else '')


_KINDS: Final[dict[str, RequestKind]] = {
    'fraction': 'fraction',
    'fractions': 'fraction',
    'hex': 'hex',
    'bin': 'bin',
    'binary': 'bin',
    'dec': 'dec',
    'decimal': 'dec',
    'eng': 'eng',
    'engineering': 'eng',
    'sci': 'sci',
    'scientific': 'sci',
    'percent': 'percent',
    '%': 'percent',
}
_SIZED: Final[frozenset[RequestKind]] = frozenset({'fraction', 'hex', 'bin'})  # the kinds a number can follow
# "/" is short for "fraction": "as / 16", "in /16 reduce". A number can follow it without a space; after a word, it
# needs one. "reduce" (or "reduced") goes last. Longer words first, so "decimal" isn't read as "dec".
_KIND_WORDS: Final = '|'.join(re.escape(word) for word in sorted(_KINDS, key=len, reverse=True))
_REQUEST_PAT: Final = re.compile(
    rf'(?:^|\s)(in|as)\s+({_KIND_WORDS}|/)(?:(?:(?<=/)\s*|\s+)(\d+))?(?:\s+(reduced?))?\s*$',
    flags=re.IGNORECASE,
)


def split_request(text: str) -> tuple[str, Request | None]:
    """`text` without a trailing display request, and the request (or None).

    "5 / 3 as fraction" -> ("5 / 3", fraction); "x in / 16 reduce" -> ("x", fraction 16, reduced); "as hex 8" on
    its own -> ("", hex 8), which means the last result.
    """
    found = find_request(text)
    return (text, None) if found is None else (found[0], found[1])


def find_request(text: str) -> tuple[str, Request, str, str] | None:
    """Like split_request, but also the word that introduced the request ("in" or "as") and the kind's word as
    typed ("dec", or "/" for fraction), or None when there's no request."""
    m = _REQUEST_PAT.search(text)
    if m is None:
        return None
    kind = 'fraction' if m.group(2) == '/' else _KINDS[m.group(2).lower()]
    size = int(m.group(3)) if m.group(3) else None
    reduce = m.group(4) is not None
    if reduce and kind != 'fraction':
        raise CalcError(f'"{m.group(4)}" only goes with "as fraction" (after a denominator: "as fraction 16 reduce")')
    if kind == 'fraction' and size == 0:
        raise CalcError('The denominator for "as fraction" must be at least 1')
    if kind not in _SIZED and size is not None:
        raise CalcError(f'"{Request(kind)}" takes no number after it')
    if kind in ('hex', 'bin') and size is not None and size > MAX_PAD:
        raise CalcError(f'Results can be zero-padded to at most {MAX_PAD:,} digits')
    return text[: m.start()].rstrip(), Request(kind, size, reduce), m.group(1).lower(), m.group(2)


def request_span(text: str) -> int | None:
    """Where a trailing display request starts in `text` (for colouring it), or None."""
    m = _REQUEST_PAT.search(text)
    if m is None:
        return None
    return m.start() + (len(m.group()) - len(m.group().lstrip()))


# ----------------------------------------------------------------------------------------------
# The result of formatting
# ----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Shown:
    """A number as shown: `text` is what's copied; `approximate` adds a "≈" in front for display."""

    text: str
    approximate: bool = False
    note: str | None = None  # a remark for under the result, e.g. how far off a fraction is

    @property
    def display(self) -> str:
        return f'≈{self.text}' if self.approximate else self.text


def show_number(
    value: Number,
    settings: Settings,
    *,
    request: Request | None = None,
    grouping: bool = True,
    use_format: bool = True,
    mixed: bool = False,
) -> Shown:
    """`value` as the settings and `request` say it should be shown.

    grouping:   whether the commas setting applies (it's off inside lists, where 1,000 would be ambiguous)
    use_format: whether calc mode's "format" setting applies (convert and time mode always show decimal)
    mixed:      fractions as mixed numbers ("1 1/2") rather than improper ones ("3/2")
    """
    group = grouping and settings.commas
    if request is not None:
        return _requested(value, request, settings, group=group, mixed=mixed)
    if use_format and settings.display_format in ('bin', 'hex'):
        integer = whole_number(value)
        if integer is not None:
            return _register(integer, settings.display_format, settings.pad or None, settings, group=group)
    if use_format and settings.display_format == 'eng':
        text = _engineering(value, settings)
        if text is not None:
            return Shown(text)
    return Shown(_decimal(value, settings, group=group, pad=settings.pad if use_format else 0))


def _requested(value: Number, request: Request, settings: Settings, *, group: bool, mixed: bool) -> Shown:
    """`value` as a one-off request asks ("as fraction 16", "as hex 8", "as eng", ...)."""
    match request.kind:
        case 'fraction':
            shown = _fraction(value, request.size, mixed=mixed, reduce=request.reduce)
        case 'hex' | 'bin':
            integer = whole_number(value)
            if integer is None:
                plain = _decimal(value, settings, group=group, pad=0)
                raise CalcError(f"Only whole numbers can be shown {request}, and {plain} isn't one")
            shown = _register(integer, request.kind, request.size, settings, group=group)
        case 'dec':
            shown = Shown(_decimal(value, settings, group=group, pad=0))
        case 'eng' | 'sci' | 'percent':
            shown = _notation(value, request.kind, settings, group=group)
    return shown


def _notation(value: Number, kind: RequestKind, settings: Settings, *, group: bool) -> Shown:
    """`value` in engineering form ("eng"), scientific notation ("sci") or as a percentage ("percent")."""
    if kind == 'percent':
        return Shown(f'{_decimal(_times_100(value), settings, group=group, pad=0)}%')
    text = _engineering(value, settings) if kind == 'eng' else _scientific(value, settings)
    if text is not None:
        return Shown(text)
    if kind == 'eng':
        return _plain_instead(value, settings, group=group, why=_why_not_engineering(value, settings))
    return Shown(_decimal(value, settings, group=group, pad=0))  # infinity or NaN: no scientific form


def format_number(value: Number, settings: Settings, *, grouping: bool = True, use_format: bool = True) -> str:
    """`value` as shown with the current settings (the common case of show_number)."""
    return show_number(value, settings, grouping=grouping, use_format=use_format).text


# ----------------------------------------------------------------------------------------------
# Decimal display, with places
# ----------------------------------------------------------------------------------------------


def to_decimal(value: Number, precision: int) -> Decimal | float:
    """A Fraction or int as a Decimal (a Fraction rounded once, to `precision`); floats stay floats."""
    if isinstance(value, Fraction):
        with localcontext() as ctx:
            ctx.prec = precision
            return Decimal(value.numerator) / Decimal(value.denominator)
    if isinstance(value, int):
        return decimal_of_int(value)  # exact; str(int) refuses numbers over 4,300 digits
    return value


def _decimal(value: Number, settings: Settings, *, group: bool, pad: int) -> str:
    number = to_decimal(value, settings.precision)
    if isinstance(number, float):
        if not math.isfinite(number):
            return repr(number)
        places = settings.places
        text = repr(number) if places is None else _with_places(Decimal(repr(number)), places, settings.places_fixed)
    elif not number.is_finite():
        return str(number)
    elif settings.places is None:
        text = str(clean_decimal(number, settings.precision))
    else:
        text = _with_places(clean_decimal(number, settings.precision), settings.places, settings.places_fixed)

    match = _NUMBER_TEXT_PAT.match(text)
    if match is None:  # can't happen: the pattern matches any string
        return text
    sign, integer_digits, rest = match.groups()  # rest: fraction and/or exponent
    if pad and 'E' not in rest:  # (zeros in front of 1E+40 would only make it look like a different number)
        integer_digits = integer_digits.zfill(pad)
    if group and integer_digits:
        integer_digits = _group(integer_digits, ',', 3)
    return f'{sign}{integer_digits}{rest}'


def _with_places(value: Decimal, places: int, fixed: bool) -> str:
    """`value` rounded half-up to `places` decimals: exactly that many when `fixed` (3.00), otherwise
    without trailing zeros (3). A number too long to write out at the precision (clean_decimal leaves
    it with a positive exponent: 1.23E+40) keeps its exponent form, with the part before the exponent
    rounded instead. Small numbers are just rounded: 1E-7 is 0 (0.00 fixed)."""
    power = value.as_tuple().exponent
    if isinstance(power, int) and power > 0:
        mantissa, exponent = f'{value:E}'.split('E')
        rounded = _round_places(Decimal(mantissa), places, fixed)
        if abs(Decimal(rounded)) >= 10:  # 9.999E+40 rounds up to 10.00: write it as 1.00E+41
            rounded = _round_places(Decimal(rounded) / 10, places, fixed)
            exponent = f'{int(exponent) + 1:+d}'
        return f'{rounded}E{exponent}'
    return _round_places(value, places, fixed)


def _round_places(value: Decimal, places: int, fixed: bool) -> str:
    with localcontext() as ctx:
        ctx.prec = max(ctx.prec, value.adjusted() + places + 2, 1)
        rounded = value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    if rounded.is_zero():
        rounded = abs(rounded)  # -0.00 shows as 0.00
    text = format(rounded, 'f')
    if not fixed and '.' in text:
        text = text.rstrip('0').removesuffix('.')
    return text


def raw_text(value: Number, precision: int) -> str:
    """A number at full precision, with no grouping, padding or rounding for display: what "copy raw"
    copies, and what carries over to another mode. A Fraction is rounded once, to `precision`."""
    number = to_decimal(value, precision)
    if isinstance(number, float):
        return repr(number)
    if not number.is_finite():
        return str(number)
    return str(clean_decimal(number, max(precision, len(number.as_tuple().digits))))


# ----------------------------------------------------------------------------------------------
# Hex and binary, with register width
# ----------------------------------------------------------------------------------------------


def _register(integer: int, kind: str, pad: int | None, settings: Settings, *, group: bool) -> Shown:
    """A whole number in hex or binary. With a width set, negative numbers are shown as the bit
    pattern a register of that width holds, and everything is padded to the full width."""
    binary = kind == 'bin'
    width = settings.width
    note = None
    shown = integer
    if width is not None:
        if -(1 << (width - 1)) <= integer < (1 << width):
            shown = integer % (1 << width)
            if pad is None:
                pad = width if binary else width // 4
        else:
            what = int_text(integer) if integer.bit_length() <= 128 else 'The number'
            note = f"{what} doesn't fit in {width} bits, so it's shown as a plain number"
    digits = format(abs(shown), 'b' if binary else 'X').zfill(pad or 0)
    if group:
        digits = _group(digits, '_', 4)  # Python's own grouping for binary and hex
    return Shown(f'{"-" if shown < 0 else ""}{"0b" if binary else "0x"}{digits}', note=note)


# ----------------------------------------------------------------------------------------------
# Fractions
# ----------------------------------------------------------------------------------------------


def nearest_fraction(exact: Fraction, denominator: int | None) -> Fraction:
    """What "as fraction" shows for `exact`: the nearest fraction with that denominator, a half rounding away
    from zero (as "places" rounds), or without one the closest with a denominator up to MAX_DENOMINATOR."""
    if denominator is None:
        return exact.limit_denominator(MAX_DENOMINATOR)
    steps = math.floor(abs(exact) * denominator + Fraction(1, 2))
    return Fraction(-steps if exact < 0 else steps, denominator)


def _fraction(value: Number, denominator: int | None, *, mixed: bool, reduce: bool = False) -> Shown:
    """`value` as a fraction: over `denominator` when one is given (8/16, not 1/2) unless `reduce`, else reduced."""
    exact = _as_fraction(value)
    nearest = nearest_fraction(exact, denominator)
    text = fraction_text(nearest, mixed=mixed, denominator=None if reduce else denominator)
    if nearest == exact:
        return Shown(text)
    note = None
    if denominator is None:
        error = abs(exact - nearest)
        with localcontext() as ctx:
            ctx.prec = 2
            off = Decimal(error.numerator) / Decimal(error.denominator)  # (a float would underflow to 0)
        note = f'off by {off:G}'
    return Shown(text, approximate=True, note=note)


def _as_fraction(value: Number) -> Fraction:
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise CalcError(f'{value} has no fraction')
        check_fraction_size(value)
    if isinstance(value, float) and not math.isfinite(value):
        raise CalcError(f'{value!r} has no fraction')
    return Fraction(value)


def check_fraction_size(value: Decimal) -> None:
    """Refuse a Decimal whose exact fraction would have more than MAX_INT_DIGITS digits: Fraction(1E+10000000)
    builds a ten-million-digit int, and showing it takes minutes, in a single C call that Ctrl+C can't stop."""
    if value.is_finite() and abs(value.adjusted()) > MAX_INT_DIGITS:
        raise CalcError(f'{value} is too large or too small to work with as an exact fraction')


def rounded_for_display(value: Fraction, settings: Settings, request: Request | None = None) -> Fraction:
    """The value show_number(value, ...) shows, exactly: a Fraction rounded as the display rounds it, by a
    fraction request, the places setting, or else the precision. (Convert mode carries this into the next unit,
    so a remainder that rounds up to a whole unit is never shown: 5 ft 12 in becomes 6 ft 0 in.)"""
    if request is not None and request.kind == 'fraction':
        return nearest_fraction(value, request.size)
    number = to_decimal(value, settings.precision)
    assert isinstance(number, Decimal)
    if settings.places is not None:
        number = Decimal(_with_places(clean_decimal(number, settings.precision), settings.places, fixed=False))
    return Fraction(number)


def fraction_text(value: Fraction, *, mixed: bool, denominator: int | None = None) -> str:
    """ "3/2", or with mixed: "1 1/2"; whole numbers as "3".

    denominator: show it over this denominator rather than reduced (`value` must be a whole number of steps of
    it): 1/2 over 16 is "8/16", and 2 is "32/16", or with mixed "2" (and 0 is "0"), since there's no fraction
    part to show."""
    if denominator is not None:
        return _over_denominator(value, denominator, mixed=mixed)
    if value.denominator == 1:
        return int_text(value.numerator)
    if not mixed or abs(value) < 1:
        return f'{int_text(value.numerator)}/{int_text(value.denominator)}'
    whole, rest = divmod(abs(value.numerator), value.denominator)
    return f'{"-" if value < 0 else ""}{int_text(whole)} {int_text(rest)}/{int_text(value.denominator)}'


def _over_denominator(value: Fraction, denominator: int, *, mixed: bool) -> str:
    """fraction_text with a denominator given: "8/16", "32/16", or mixed "1 8/16", "2", "0"."""
    steps = value * denominator
    assert steps.denominator == 1, 'the value must be a whole number of 1/denominator'
    sign = '-' if value < 0 else ''
    numerator = abs(steps.numerator)
    whole, rest = divmod(numerator, denominator) if mixed else (0, numerator)
    if mixed and rest == 0:
        return f'{sign}{int_text(whole)}' if whole else '0'
    fraction = f'{int_text(rest)}/{int_text(denominator)}'
    return f'{sign}{int_text(whole)} {fraction}' if whole else f'{sign}{fraction}'


# ----------------------------------------------------------------------------------------------
# Decimals: tidying and engineering form
# ----------------------------------------------------------------------------------------------


def clean_decimal(value: Decimal, precision: int) -> Decimal:
    """Tidy a result for display and storage without rounding it.

    - trailing zeros after the decimal point go:  1.500 -> 1.5,  2.000 -> 2
    - negative zero becomes zero:                 -0.0 -> 0
    - a positive exponent is written out in full when every digit is significant: 5E+3 -> 5000

    A number with more integer digits than `precision` keeps its exponent (2**100 at 28 digits
    shows as 1.267650600228229401496703205E+30), because writing it out would show the digits
    that were rounded away as zeros. Exact integers, such as factorial(30), are never affected.

    Decimal.normalize() isn't used because it rounds to the context precision, which would
    silently shorten a literal typed with more digits than that.
    """
    if type(value) is not Decimal:
        value = Decimal(value)  # a subclass, such as the running total: shown and stored as a plain Decimal
    if not value.is_finite():
        return value
    if value.is_zero():
        return Decimal(0)
    sign, digit_tuple, exponent = value.as_tuple()
    if not isinstance(exponent, int) or exponent == 0:  # (only NaN and Infinity have string exponents)
        return value
    digits = list(digit_tuple)
    if exponent < 0:
        # drop trailing zeros after the decimal point
        while exponent < 0 and len(digits) > 1 and digits[-1] == 0:
            digits.pop()
            exponent += 1
    else:
        # already in scientific form: drop the coefficient's trailing zeros, then write the
        # number out in full if all of its digits fit within the precision
        while len(digits) > 1 and digits[-1] == 0:
            digits.pop()
            exponent += 1
        if len(digits) + exponent <= precision:
            digits.extend([0] * exponent)
            exponent = 0
    return Decimal((sign, tuple(digits), exponent))


def _plain(value: Decimal) -> str:
    """A finite Decimal without exponent notation or trailing zeros after the point, and without rounding."""
    sign, digit_tuple, exponent = value.as_tuple()
    if not isinstance(exponent, int):
        return str(value)  # NaN or Infinity
    digits = list(digit_tuple)
    while exponent < 0 and len(digits) > 1 and digits[-1] == 0:
        digits.pop()
        exponent += 1
    return format(Decimal((sign, tuple(digits), exponent)), 'f')


def engineering(value: Decimal, precision: int, places: int | None = None, fixed: bool = False) -> str | None:
    """A finite value as a mantissa from 1 up to 1000 plus an SI prefix: 4700 -> "4.7k", 2.2E-7 -> "220n".

    None when the value is outside the prefixes' range (beyond 10^27), or has been rounded to fewer
    digits than it has integer digits (written out, it would show rounded-away digits as zeros).
    places: decimals for the mantissa, if set (exactly that many when `fixed`, else at most).
    """
    value = clean_decimal(value, precision)
    if value.is_zero():
        return '0' if places is None else _round_places(value, places, fixed)
    sign, digits, exponent = value.as_tuple()
    if not isinstance(exponent, int) or exponent > 0:
        # not finite, or a positive exponent, which clean_decimal leaves only on a rounded number
        # too long to write out
        return None
    power = value.adjusted() // 3 * 3
    mantissa = Decimal((sign, digits, exponent - power))
    if places is None:
        text = _plain(mantissa)
    else:
        text = _round_places(mantissa, places, fixed)
        if abs(Decimal(text)) >= 1000:  # 999.999 rounds up to 1000.00: write it as 1.00k
            power += 3
            text = _round_places(Decimal(text).scaleb(-3), places, fixed)
    prefix = ENGINEERING_PREFIXES.get(power)
    return None if prefix is None else text + prefix


def _engineering(value: Number, settings: Settings) -> str | None:
    exact = _exact_decimal(value, settings.precision)
    if not exact.is_finite():
        return None
    return engineering(exact, settings.precision, settings.places, settings.places_fixed)


def _plain_instead(value: Number, settings: Settings, *, group: bool, why: str) -> Shown:
    """`value` as a plain decimal, with a note saying why it isn't shown as asked."""
    return Shown(_decimal(value, settings, group=group, pad=0), note=f"{why}, so it's shown as a plain number")


def _why_not_engineering(value: Number, settings: Settings) -> str:
    """Why engineering() gave None for a finite `value`."""
    exact = clean_decimal(_exact_decimal(value, settings.precision), settings.precision)
    if not exact.is_finite():
        return "It isn't a finite number"
    if not min(ENGINEERING_PREFIXES) <= exact.adjusted() // 3 * 3 <= max(ENGINEERING_PREFIXES):
        return 'No SI prefix goes that far (they run from y, 1E-24, to Y, 1E+24)'
    return 'Its last digits were rounded away, and engineering form would show them as zeros'


def _exact_decimal(value: Number, precision: int) -> Decimal:
    """`value` as a Decimal: a float as the shortest decimal that reads back as it (0.1, not 0.1000000000000000055)."""
    number = to_decimal(value, precision)
    return Decimal(repr(number)) if isinstance(number, float) else number


def _times_100(value: Number) -> Number:
    """`value` as a percentage, exactly: 0.125 -> 12.5. A float goes through its shortest decimal, so 0.07 is 7
    (0.07 * 100 in floats is 7.000000000000001)."""
    if isinstance(value, float):
        return Decimal(repr(value)).scaleb(2) if math.isfinite(value) else value
    if isinstance(value, Decimal):
        return value.scaleb(2)  # exact: only the exponent changes
    return value * 100


def scientific(value: Decimal, precision: int, places: int | None = None, fixed: bool = False) -> str:
    """A finite value as a mantissa from 1 up to 10 and a power of ten: 4700 -> "4.7E+3", 0.00022 -> "2.2E-4",
    written the way it can be typed back in. Not rounded (beyond `precision`), unless `places` is set: then the
    mantissa has that many decimals (exactly that many when `fixed`, else at most)."""
    value = clean_decimal(value, precision)
    if value.is_zero():
        mantissa_text = '0' if places is None else _round_places(value, places, fixed)
        return f'{mantissa_text}E+0'
    power = value.adjusted()
    mantissa = value.scaleb(-power)
    if places is None:
        text = _plain(mantissa)
    else:
        text = _round_places(mantissa, places, fixed)
        if abs(Decimal(text)) >= 10:  # 9.996 rounds up to 10.00: write it as 1.00E+1
            power += 1
            text = _round_places(Decimal(text).scaleb(-1), places, fixed)
    return f'{text}E{power:+d}'


def _scientific(value: Number, settings: Settings) -> str | None:
    exact = _exact_decimal(value, settings.precision)
    if not exact.is_finite():
        return None
    return scientific(exact, settings.precision, settings.places, settings.places_fixed)


def _group(digits: str, separator: str, size: int) -> str:
    """Insert `separator` every `size` digits, counting from the right."""
    head = len(digits) % size or size
    parts = [digits[:head]] + [digits[i : i + size] for i in range(head, len(digits), size)]
    return separator.join(parts)
