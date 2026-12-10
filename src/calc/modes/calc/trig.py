"""Trigonometric and hyperbolic functions at full Decimal precision.

Python's math module works in floats, so sin(pi) there is 1.2246467991473532E-16 and tan(pi/4) is
0.9999999999999999: about 16 significant digits, shown as if they were exact. These work at the
precision setting instead, with guard digits, so every digit shown is right for the argument given.

One adjustment is made for sin, cos and tan. calc's pi is itself rounded to the precision, so sin(pi) is
the sine of a number a few units in the last place away from pi: about 1E-28 at 28 digits, a value that
says more about pi's rounding than about the sine. When a short number (0, 1, 0.5, ...) lies closer to
the result than the argument's own rounding can account for, that number is given (sin(pi) is 0,
tan(pi/4) is 1, cos(pi/3) is 0.5). The sine of an exact small argument, such as sin(1E-30), is far
outside that margin, and is left as it is.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from decimal import MAX_EMAX, MIN_EMIN, Context, Decimal, getcontext, localcontext
from typing import Final

from ...constants import precise_constant

_GUARD: Final = 12  # extra digits carried while working
# sin, cos and tan reduce their argument by multiples of pi, which takes pi to as many digits as the argument
# has before its decimal point: this many is about a tenth of a second
MAX_MAGNITUDE: Final = 10_000


@contextmanager
def _working(extra: int = 0) -> Iterator[Context]:
    """A context with guard digits (and room for any exponent); yields the caller's context."""
    outer = getcontext()
    with localcontext(prec=outer.prec + _GUARD + extra, Emax=MAX_EMAX, Emin=MIN_EMIN):
        yield outer


def _done(value: Decimal, outer: Context) -> Decimal:
    """`value` rounded once, in the caller's context: to its precision, and within its range of exponents."""
    return outer.plus(value)


def _pi() -> Decimal:
    return precise_constant('pi', getcontext().prec)


def _domain(name: str, needs: str, *args: Decimal) -> ValueError:
    shown = ', '.join(str(arg) for arg in args)
    return ValueError(f'{name}() needs {needs}, not {shown}')


# ----------------------------------------------------------------------------------------------
# Sine and cosine
# ----------------------------------------------------------------------------------------------


def _halvings(precision: int) -> int:
    """How many times _sin_cos_small halves the angle at this precision."""
    return min(int(precision**0.5) // 2, 60)


def _sin_cos_small(r: Decimal, halvings: int) -> tuple[Decimal, Decimal]:
    """sin(r) and cos(r) for |r| <= pi/4: halve the angle `halvings` times, sum the series, then double back.

    Halving means the series needs far fewer terms; each doubling loses up to a bit of accuracy, which the
    caller's guard digits (_sin_cos_digits) cover."""
    x = r / 2**halvings
    # sin x = x - x^3/3! + x^5/5! - ...
    x2 = x * x
    term = x
    total = x
    n = 1
    while True:
        term = -term * x2 / ((n + 1) * (n + 2))
        n += 2
        if not term or term.adjusted() < total.adjusted() - getcontext().prec - 2:
            break
        total += term
    s = total
    c = (1 - s * s).sqrt()  # cos x is positive for |x| <= pi/4
    for _ in range(halvings):
        s, c = 2 * s * c, 1 - 2 * s * s
    return s, c


def _reduced(x: Decimal) -> tuple[Decimal, int]:
    """x - k*pi/2 for the k that leaves |r| <= pi/4, and k mod 4 (the quadrant)."""
    half_pi = _pi() / 2
    k = (x / half_pi).to_integral_value()
    return x - k * half_pi, int(k % 4)


def _sin_cos(x: Decimal, halvings: int) -> tuple[Decimal, Decimal]:
    """sin(x) and cos(x), at the current (working) precision."""
    r, quadrant = _reduced(x)
    s, c = _sin_cos_small(r, halvings)
    return ((s, c), (c, -s), (-s, -c), (-c, s))[quadrant]


@contextmanager
def _sin_cos_context(x: Decimal, name: str) -> Iterator[tuple[Context, int]]:
    """The working context for sin, cos and tan of x; yields the caller's context and the halvings to use."""
    if x.adjusted() >= MAX_MAGNITUDE:
        raise ValueError(f'{name}() is limited to numbers below 1E+{MAX_MAGNITUDE}, not {x}')
    halvings = _halvings(getcontext().prec)
    # digits lost reducing a large argument by multiples of pi/2, and doubling the angle back
    extra = max(0, x.adjusted() + 1) + halvings * 3 // 10 + 2
    with _working(extra) as outer:
        yield outer, halvings


def _snapped(result: Decimal, x: Decimal, slope: Decimal, precision: int) -> Decimal:
    """`result`, or a short number such as 0, 1 or 0.5 when it lies within the uncertainty that x's own rounding
    causes: the unit of x's last digit (or of its last digit at `precision` digits, if it has fewer), times the
    function's slope there. pi is rounded, so cos(pi/3) is 0.5 give or take that much, and is given as 0.5."""
    exponent = x.as_tuple().exponent
    if not x or not isinstance(exponent, int):
        return result
    last_place = min(exponent, x.adjusted() - precision + 1)
    margin = (abs(slope) + 1) * Decimal(1).scaleb(last_place)
    if margin.adjusted() > -(precision // 2):
        return result  # x is too uncertain for its sine to mean much (or it's a huge exact number): leave it
    if abs(result) <= margin:
        return Decimal(0)
    # the shortest number within the margin: rounded to the fewest digits first
    for place in range(result.adjusted(), margin.adjusted() - 1, -1):
        candidate = result.quantize(Decimal(1).scaleb(place))
        if abs(candidate - result) <= margin:
            significant = len(''.join(map(str, candidate.as_tuple().digits)).strip('0'))
            return candidate if significant <= precision // 2 else result
    return result


def sin(x: Decimal) -> Decimal:
    with _sin_cos_context(x, 'sin') as (outer, halvings):
        s, c = _sin_cos(x, halvings)
        return _done(_snapped(s, x, c, outer.prec), outer)


def cos(x: Decimal) -> Decimal:
    with _sin_cos_context(x, 'cos') as (outer, halvings):
        s, c = _sin_cos(x, halvings)
        return _done(_snapped(c, x, s, outer.prec), outer)


def tan(x: Decimal) -> Decimal:
    with _sin_cos_context(x, 'tan') as (outer, halvings):
        s, c = _sin_cos(x, halvings)
        if not c:
            raise ValueError(f"tan() isn't defined for {x}")
        t = s / c
        return _done(_snapped(t, x, 1 + t * t, outer.prec), outer)


# ----------------------------------------------------------------------------------------------
# Inverses
# ----------------------------------------------------------------------------------------------


def _atan_small(x: Decimal) -> Decimal:
    """atan(x) for |x| <= 1: halve the angle with atan(x) = 2 atan(x / (1 + sqrt(1 + x^2))) until x is small,
    then sum x - x^3/3 + x^5/5 - ..."""
    doublings = 0
    while abs(x) > Decimal('0.01'):
        x = x / (1 + (1 + x * x).sqrt())
        doublings += 1
    x2 = x * x
    power = x
    total = x
    n = 1
    while True:
        power = -power * x2
        n += 2
        term = power / n
        if not term or term.adjusted() < total.adjusted() - getcontext().prec - 2:
            break
        total += term
    return total * (1 << doublings)


def _atan(x: Decimal) -> Decimal:
    if not x:
        return x
    if abs(x) > 1:
        half_pi = _pi() / 2
        return (half_pi if x > 0 else -half_pi) - _atan_small(1 / x)
    return _atan_small(x)


def atan(x: Decimal) -> Decimal:
    with _working() as outer:
        return _done(_atan(x), outer)


def atan2(y: Decimal, x: Decimal) -> Decimal:
    """The angle of the point (x, y), from -pi to pi, as math.atan2 gives it."""
    with _working() as outer:
        pi = _pi()
        if x > 0:
            angle = _atan(y / x)
        elif x < 0:
            angle = _atan(y / x) + (pi if not y.is_signed() else -pi)
        elif y > 0:
            angle = pi / 2
        elif y < 0:
            angle = -pi / 2
        else:  # (0, 0), with math.atan2's signed zeros: atan2(0, -0) is pi
            angle = (-pi if y.is_signed() else pi) if x.is_signed() else Decimal(0).copy_sign(y)
        return _done(angle, outer)


def asin(x: Decimal) -> Decimal:
    if abs(x) > 1:
        raise _domain('asin', 'a number from -1 to 1', x)
    with _working() as outer:
        if abs(x) == 1:
            return _done(_pi() / 2 * x, outer)
        return _done(_atan(x / (1 - x * x).sqrt()), outer)


def acos(x: Decimal) -> Decimal:
    if abs(x) > 1:
        raise _domain('acos', 'a number from -1 to 1', x)
    with _working() as outer:
        return _done(_pi() / 2 - (_pi() / 2 * x if abs(x) == 1 else _atan(x / (1 - x * x).sqrt())), outer)


# ----------------------------------------------------------------------------------------------
# Hyperbolic functions
# ----------------------------------------------------------------------------------------------


def _small_digits(x: Decimal) -> int:
    """Digits lost to cancellation when x is small (e^x - e^-x, ln(1 + x), ...). (A tiny x never gets here: see
    _tiny.)"""
    return max(0, -x.adjusted())


def _tiny(x: Decimal) -> bool:
    """Whether x is so small that sinh, tanh, asinh and atanh of it are x to every digit shown (each is x plus
    a multiple of x cubed)."""
    return bool(x) and -2 * x.adjusted() > getcontext().prec + 2


def _overflow(name: str) -> OverflowError:
    return OverflowError(f'{name}(): the result is too large to represent')


def sinh(x: Decimal) -> Decimal:
    if _tiny(x):
        return +x
    with _working(_small_digits(x)) as outer:
        try:
            ex = x.exp()
        except ArithmeticError:
            raise _overflow('sinh') from None
        return _done((ex - 1 / ex) / 2, outer)


def cosh(x: Decimal) -> Decimal:
    with _working() as outer:
        try:
            ex = abs(x).exp()
        except ArithmeticError:
            raise _overflow('cosh') from None
        return _done((ex + 1 / ex) / 2, outer)


def tanh(x: Decimal) -> Decimal:
    if _tiny(x):
        return +x
    with _working(_small_digits(x)) as outer:
        if abs(x) > outer.prec * 2:  # 1 - tanh(x) < 2e^(-2|x|): too small to show
            return Decimal(1).copy_sign(x)
        e2x = (2 * x).exp()
        return _done((e2x - 1) / (e2x + 1), outer)


def asinh(x: Decimal) -> Decimal:
    if _tiny(x):
        return +x
    with _working(_small_digits(x)) as outer:
        magnitude = abs(x)
        result = (magnitude + (magnitude * magnitude + 1).sqrt()).ln()
        return _done(result.copy_sign(x), outer)


def acosh(x: Decimal) -> Decimal:
    if x < 1:
        raise _domain('acosh', 'a number of 1 or more', x)
    with _working() as outer:
        return _done((x + (x * x - 1).sqrt()).ln(), outer)


def atanh(x: Decimal) -> Decimal:
    if abs(x) >= 1:
        raise _domain('atanh', 'a number between -1 and 1', x)
    if _tiny(x):
        return +x
    with _working(_small_digits(x)) as outer:
        return _done(((1 + x) / (1 - x)).ln() / 2, outer)


# ----------------------------------------------------------------------------------------------
# Angles and distances
# ----------------------------------------------------------------------------------------------


def degrees(x: Decimal) -> Decimal:
    with _working() as outer:
        return _done(x * 180 / _pi(), outer)


def radians(x: Decimal) -> Decimal:
    with _working() as outer:
        return _done(x * _pi() / 180, outer)


def hypot(*coordinates: Decimal) -> Decimal:
    with _working() as outer:
        return _done(sum((c * c for c in coordinates), Decimal(0)).sqrt(), outer)


# name -> (function, how many arguments)
FUNCTIONS: Final[dict[str, tuple[Callable[..., Decimal], int | None]]] = {
    'sin': (sin, 1),
    'cos': (cos, 1),
    'tan': (tan, 1),
    'asin': (asin, 1),
    'acos': (acos, 1),
    'atan': (atan, 1),
    'atan2': (atan2, 2),
    'sinh': (sinh, 1),
    'cosh': (cosh, 1),
    'tanh': (tanh, 1),
    'asinh': (asinh, 1),
    'acosh': (acosh, 1),
    'atanh': (atanh, 1),
    'degrees': (degrees, 1),
    'radians': (radians, 1),
    'hypot': (hypot, None),
}
