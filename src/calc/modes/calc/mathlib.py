"""The math functions and constants available in calc mode.

Python's math functions convert Decimal arguments to float, so used directly they would quietly
discard the precision this calculator exists for, and their float results can't be mixed with
Decimals at all ("sqrt(2) + 1" would raise TypeError). In Decimal mode every math function is
therefore wrapped to accept and return Decimals, and wherever the decimal module can do the job
at full precision (sqrt, exp, log, floor, the constants, ...) that is used instead of the float
version. In float mode the plain math module is used.
"""

import functools
import math
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from decimal import (
    MAX_EMAX,
    MIN_EMIN,
    ROUND_CEILING,
    ROUND_DOWN,
    ROUND_FLOOR,
    ROUND_HALF_EVEN,
    Context,
    Decimal,
    DivisionByZero,
    InvalidOperation,
    localcontext,
)
from fractions import Fraction
from types import SimpleNamespace
from typing import Any, Final

from ...constants import precise_constant
from ...errors import CalcError
from ...numbers import MAX_INT_BITS, MAX_INT_DIGITS, decimal_of_int, whole_number
from . import trig

type Function = Callable[..., Any]

# Constants kept at the current precision (recomputed when it changes, once an expression has used them)
PRECISE_CONSTANTS: Final = ('pi', 'tau', 'e')

# (MAX_INT_DIGITS, from calc.numbers: integers are only converted to or from Decimals up to that
# many digits, and integer results that large are refused.)

# Functions computed at full Decimal precision (for the help text and tests)
FULL_PRECISION_FUNCTIONS: Final = (
    'sqrt',
    'exp',
    'log',
    'log10',
    'log2',
    'floor',
    'ceil',
    'trunc',
    'fabs',
    *trig.FUNCTIONS,
)

# The name of the first math function in a line whose answer came from floats (about 16 significant
# digits), so the result can be marked as approximate. Set by the wrappers below; the engine resets it
# for every line. A context variable, so the preview's thread has its own.
FLOAT_MATH: ContextVar[str | None] = ContextVar('float_math', default=None)


# --------------------------------------------------------------------------------------------
# Conversions
# --------------------------------------------------------------------------------------------


def whole(value: Decimal) -> int | None:
    """A finite, whole Decimal as an int, or None (also for ones too large to convert sensibly)."""
    return whole_number(value)


def check_int_size(value: int) -> int:
    """`value`, unless it has too many digits to work with (see MAX_INT_DIGITS)."""
    if value.bit_length() > MAX_INT_BITS:
        raise CalcError(f'The result would have more than {MAX_INT_DIGITS:,} digits')
    return value


def as_index(value: Any) -> Any:
    """A whole Decimal as an int, for places that insist on integers; anything else unchanged."""
    if isinstance(value, Decimal):
        integer = whole(value)
        return integer if integer is not None else value
    return value


def floor_divmod(x: Decimal, y: Decimal) -> tuple[Decimal, Decimal]:
    """Python's divmod for Decimals, exactly: the quotient is floored and the remainder takes the
    divisor's sign (Decimal's own // and % truncate toward zero instead, so -7 // 2 would be -3).

    Raises what Decimal raises for a zero divisor, or for a quotient with more digits than the
    precision when the operands aren't whole.
    """
    ix, iy = whole(x), whole(y)
    if ix is not None and iy is not None and iy:
        iq, ir = divmod(ix, iy)  # exact at any size, with Python's semantics
        return Decimal(iq), Decimal(ir)
    try:
        q, r = divmod(x, y)  # exact, but truncating
    except InvalidOperation:
        # the quotient has more digits than the precision ("-1E+40 // 0.25"): work it out exactly
        exact = _exact_floor_divmod(x, y)
        if exact is None:
            raise
        return exact
    if r.is_finite() and r and (r < 0) != (y < 0):
        q, r = q - 1, r + y
    return q, r


def _exact_floor_divmod(x: Decimal, y: Decimal) -> tuple[Decimal, Decimal] | None:
    """divmod(x, y) with Fractions, when the numbers are small enough for that to be quick."""
    sizes = (x.adjusted() - y.adjusted(), abs(x.adjusted()), abs(y.adjusted()))
    if not (x.is_finite() and y.is_finite()) or y.is_zero() or max(sizes) >= MAX_INT_DIGITS:
        return None
    fx, fy = Fraction(x), Fraction(y)
    quotient = fx // fy
    remainder = fx - quotient * fy  # a terminating decimal, since x and y are
    places = max(0, -min(_exponent(x), _exponent(y)))
    scaled = remainder * 10**places
    return Decimal(quotient), Decimal(int(scaled)).scaleb(-places, Context(prec=MAX_INT_DIGITS + places + 1))


def _exponent(value: Decimal) -> int:
    exponent = value.as_tuple().exponent
    return exponent if isinstance(exponent, int) else 0


def to_math_arg(value: Any) -> Any:
    """A Decimal as the int (when whole) or float that math.* accepts; anything else unchanged."""
    if isinstance(value, Decimal):
        integer = whole(value)
        return integer if integer is not None else float(value)
    return value


def from_math_result(value: Any) -> Any:
    """A math.* result as a Decimal, leaving bools and non-numbers alone."""
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        return Decimal(repr(value))  # the float's shortest repr, not its exact binary expansion
    if isinstance(value, int):
        return decimal_of_int(check_int_size(value))
    if isinstance(value, tuple):
        return tuple(from_math_result(item) for item in value)
    return value


def _decimal_arg(value: Any) -> Decimal | None:
    """`value` as a Decimal, if it is a number that can be one."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        return Decimal(repr(value))
    return None


# --------------------------------------------------------------------------------------------
# Wrappers
# --------------------------------------------------------------------------------------------


def wrap(fn: Function) -> Function:
    """Make a math.* function take and return Decimals (computing with floats in between)."""

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        converted = {key: to_math_arg(arg) for key, arg in kwargs.items()}
        with explained_errors(fn, args):
            result = fn(*map(to_math_arg, args), **converted)
        if FLOAT_MATH.get() is None and _approximate(result):
            FLOAT_MATH.set(getattr(fn, '__name__', 'a math function'))
        return from_math_result(result)

    return wrapper


def _approximate(result: Any) -> bool:
    """Whether a math.* result is a float that's probably rounded: any but a whole number a float holds exactly."""
    if isinstance(result, tuple):
        return any(_approximate(item) for item in result)
    if not isinstance(result, float) or not math.isfinite(result):
        return False
    return not (result.is_integer() and abs(result) < 2**53)


def _full_precision(name: str, compute: Callable[..., Decimal], arity: int | None) -> Function:
    """math.<name> computed by `compute` at full Decimal precision, for finite real arguments (anything else
    goes to the float version, which gives math's own answer or error)."""
    fn = getattr(math, name)
    float_version = wrap(fn)

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        decimals = [_decimal_arg(arg) for arg in args]
        if (
            not kwargs
            and (arity is None or len(args) == arity)
            and all(d is not None and d.is_finite() for d in decimals)
        ):
            return compute(*decimals)
        return float_version(*args, **kwargs)

    return wrapper


def explaining_errors(fn: Function) -> Function:
    """`fn` (a math.* function) with its domain errors explained, as in explained_errors."""

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        with explained_errors(fn, args):
            return fn(*args, **kwargs)

    return wrapper


# math's messages for an argument out of range, and what each needs instead (None: no number would do)
_DOMAIN_NEEDS: Final[tuple[tuple[str, str | None], ...]] = (
    ('expected a nonnegative input', "a number that isn't negative"),
    ('expected a positive input', 'a number greater than 0'),
    ('expected a number in range from -1 up to 1', 'a number from -1 to 1'),
    ('expected a number between -1 and 1', 'a number between -1 and 1'),
    ('expected argument value > -1', 'a number greater than -1'),
    ('expected argument value not less than 1', 'a number of 1 or more'),
    ('expected a noninteger or positive integer', 'a number other than 0 or a negative whole number'),
    ('expected a finite input', 'a finite number'),
    ('math domain error', None),
)


@contextmanager
def explained_errors(fn: Function, args: tuple[Any, ...]) -> Iterator[None]:
    """Turn math's ValueError for an argument out of range into one that names the function and the
    numbers as typed: "sqrt() needs a number that isn't negative, not -1", rather than "expected a
    nonnegative input, got -1.0" (the float behind the scenes). "math range error" (an
    OverflowError) says the result is too large."""
    name = getattr(fn, '__name__', 'the function')
    try:
        yield
    except ValueError as error:
        message = str(error)
        if not args or message.startswith(f'{name}('):  # e.g. "factorial() not defined for negative values"
            raise
        shown = ', '.join(str(arg) if isinstance(arg, Decimal) else repr(arg) for arg in args)
        base = re.sub(r',? got .*$', '', message)
        found = [needs for phrase, needs in _DOMAIN_NEEDS if base.startswith(phrase)]
        if not found:
            explained = f'{name}(): {base} ({shown})'
        elif found[0] is None:
            explained = f"{name}() isn't defined for {shown}"
        elif len(args) == 1:
            explained = f'{name}() needs {found[0]}, not {shown}'
        else:  # which number was out of range isn't known: "log(5, 0)"
            explained = f"{name}({shown}) isn't defined: {name}() needs {found[0]}"
        raise ValueError(explained) from None
    except OverflowError as error:
        if str(error) != 'math range error':
            raise
        raise OverflowError(f'{name}(): the result is too large to represent') from None


def _exact(method: str, fallback: Function, *, positive: bool = False) -> Function:
    """Use the Decimal method `method` (full precision); fall back to the float version when it can't do the job.

    positive: the function is only defined for positive arguments. Decimal's logarithms return
    -Infinity for zero where math raises ValueError, so zero goes to the float version too.
    """
    float_version = wrap(fallback)

    @functools.wraps(fallback)
    def wrapper(value: Any, *args: Any, **kwargs: Any) -> Any:
        d = _decimal_arg(value)
        if d is not None and not args and not kwargs and not (positive and d.is_zero()):
            try:
                return getattr(d, method)()
            except InvalidOperation:
                pass  # e.g. sqrt(-1): let math.* raise its usual, clearer error
        return float_version(value, *args, **kwargs)

    return wrapper


_float_log = wrap(math.log)


def _check_log_base(x: Any, base: Any) -> None:
    """log(x, 1) would divide by log(1), which is 0: say so, rather than "division by zero"."""
    if base is not None and not isinstance(base, bool) and isinstance(base, (Decimal, int, float)) and base == 1:
        shown = ', '.join(str(arg) if isinstance(arg, Decimal) else repr(arg) for arg in (x, base))
        raise ValueError(f"log({shown}) isn't defined: log() can't use 1 as a base")


@functools.wraps(math.log)
def _log(x: Any, base: Any = None) -> Any:
    _check_log_base(x, base)
    d = _decimal_arg(x)
    b = None if base is None else _decimal_arg(base)
    # zero goes to math.log, which raises ValueError (Decimal's ln() would return -Infinity)
    if d is not None and not d.is_zero() and (base is None or (b is not None and not b.is_zero())):
        try:
            if b is None:
                return d.ln()
            # Guard digits, so that e.g. log(1000, 10) and log(8, 2) come out exact
            with localcontext() as ctx:
                ctx.prec += 10
                result = d.log10() if b == 10 else d.ln() / b.ln()
            return +result  # round to the caller's precision
        except InvalidOperation, DivisionByZero:
            pass  # log of a negative number, base 1, ...: let math.log raise its usual error
    return _float_log(x) if base is None else _float_log(x, base)


@functools.wraps(math.log2)
def _log2(x: Any) -> Any:
    return _log(x, 2)


def _integer_part(fn: Function, rounding: str) -> Function:
    """math.floor/ceil/trunc, exact for Decimals and returning Decimals.

    A finite Decimal is rounded with to_integral_value, which needs no int: math.floor would
    build one, which for 1E+9999999999 never finishes.
    """

    @functools.wraps(fn)
    def wrapper(value: Any) -> Any:
        if isinstance(value, Decimal) and value.is_finite():
            return value.to_integral_value(rounding=rounding)
        return from_math_result(fn(value))  # floats, ints, and Infinity/NaN (for math's own error)

    return wrapper


def _bounded(fn: Function, log_size: Callable[..., float], *, decimal: bool = True) -> Function:
    """An integer function (factorial, comb, perm) that refuses results too large to work with.

    log_size estimates log(result) from the arguments, so the check happens before the work.
    decimal: whether to wrap it to take and return Decimals.
    """
    wrapped = wrap(fn) if decimal else fn

    @functools.wraps(fn)
    def wrapper(*args: Any) -> Any:
        ints = [to_math_arg(arg) for arg in args]
        if all(type(n) is int and n >= 0 for n in ints):
            try:
                too_big = log_size(*ints) / math.log(10) > MAX_INT_DIGITS
            except ValueError:
                too_big = False  # let fn give its own answer or error
            except OverflowError:  # a number too large even for a float: the result has more digits than that
                too_big = True
            if too_big:
                raise CalcError(f'The result would have more than {MAX_INT_DIGITS:,} digits')
        return wrapped(*args)

    return wrapper


def _log_factorial(n: int) -> float:
    return math.lgamma(n + 1)


def _log_comb(n: int, k: int) -> float:
    if k > n:
        return 0.0
    k = min(k, n - k)
    if k == 0:
        return 0.0  # comb(n, 0) and comb(n, n) are 1, however large n is
    try:
        return math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)
    except OverflowError:  # n is too large for a float: comb(n, k) < n**k / k!
        return k * math.log(n) - math.lgamma(k + 1)


def _log_perm(n: int, k: int | None = None) -> float:
    if k is None:
        return math.lgamma(n + 1)
    if k > n or k == 0:
        return 0.0
    try:
        return math.lgamma(n + 1) - math.lgamma(n - k + 1)
    except OverflowError:  # n is too large for a float: perm(n, k) < n**k
        return k * math.log(n)


def _round(number: Any, ndigits: Any = None) -> Any:
    """The builtin round(), exact for Decimals (with ties going to the even digit, as in Python).

    round(2.675, 2) is 2.68: 2.675 is exact here, unlike the float 2.67499999... The builtin
    can't take a Decimal ndigits, and would build an int for round(x) (forever, for 1E+9999999999).
    """
    n = None if ndigits is None else as_index(ndigits)
    if not isinstance(number, Decimal) or not number.is_finite():
        return round(number) if n is None else round(number, n)
    if n is None:
        return number.to_integral_value(rounding=ROUND_HALF_EVEN)
    if not isinstance(n, int):
        raise TypeError(f"'{type(ndigits).__name__}' object cannot be interpreted as an integer")
    exponent = number.as_tuple().exponent
    if isinstance(exponent, int) and exponent >= -n:
        return number  # no more than n decimal places already
    if number.adjusted() + n + 1 < 0:
        return Decimal(0)  # rounding to a place above the first digit, as round(1.23, -5) and round(1.23, -10**9)
    with localcontext(Emax=MAX_EMAX, Emin=MIN_EMIN) as ctx:
        # room for every digit kept, and one more for a carry: 9.99 to 1 place is 10.0
        ctx.prec = max(ctx.prec, number.adjusted() + n + 2)
        return number.quantize(Decimal(1).scaleb(-n), rounding=ROUND_HALF_EVEN)


_float_fabs = wrap(math.fabs)


@functools.wraps(math.fabs)
def _fabs(value: Any) -> Any:
    return abs(value) if isinstance(value, Decimal) else _float_fabs(value)


def _int_args(fn: Function) -> Function:
    """Let a builtin that insists on ints, such as hex() or range(), accept whole Decimals."""

    @functools.wraps(fn, updated=())  # range is a class; don't copy its __dict__ onto a function
    def wrapper(*args: Any) -> Any:
        return fn(*map(as_index, args))

    return wrapper


# --------------------------------------------------------------------------------------------
# Libraries: what goes into the expression namespace
# --------------------------------------------------------------------------------------------

_INTEGER_FORMAT_TYPES: Final = frozenset('bcdoxX')


def _format(value: Any, spec: str = '') -> str:
    """The builtin format(), but "format(255, 'x')" works: Decimal has no integer presentation types."""
    if spec[-1:] in _INTEGER_FORMAT_TYPES:
        value = as_index(value)
    return format(value, spec)


# builtins replaced in both libraries: most refuse Decimals because they need true integers, and
# round needs Decimal-specific handling to give Python's answers. (The engine adds divmod and pow,
# which share the // % and ** operators' handling.) range isn't one of them: it stays the class, so
# isinstance(x, range) works, and the call helper retries range(Decimal('5')) with an int anyway.
_BUILTINS: Final[dict[str, Function]] = {
    **{fn.__name__: _int_args(fn) for fn in (bin, hex, oct, chr)},
    'format': _format,
    'round': _round,
}


@dataclass
class Library:
    """Everything calc mode puts into the expression namespace for one kind of arithmetic."""

    math_names: dict[str, Any]  # what "from math import ..." can import
    module: Any  # what the name "math" refers to
    extras: dict[str, Any]  # other names: hex/range/..., Decimal

    def entries(self) -> dict[str, Any]:
        return {**self.math_names, **self.extras, 'math': self.module}

    def set_constant(self, name: str, value: Any) -> None:
        self.math_names[name] = value
        setattr(self.module, name, value)


def _public_math_names() -> list[str]:
    return [name for name in dir(math) if not name.startswith('_')]


class MathModule(SimpleNamespace):
    """calc mode's own "math": what "import math" gives, and "math.sqrt" reads."""

    def __repr__(self) -> str:
        return "<module 'math' (calc's own)>"


def decimal_library() -> Library:
    """Decimal-aware math. 'pow' is left out of the bare names because math.pow returns a float,
    while the builtin pow handles Decimals exactly; "math.pow" is still available."""
    names: dict[str, Any] = {}
    for name in _public_math_names():
        if name == 'pow':
            continue
        obj = getattr(math, name)
        if callable(obj):
            names[name] = wrap(obj)
        elif isinstance(obj, float):
            names[name] = Decimal(repr(obj))  # replaced with full-precision values when used
        else:
            names[name] = obj
    names.update(
        sqrt=_exact('sqrt', math.sqrt),
        exp=_exact('exp', math.exp),
        log=_log,
        log2=_log2,
        log10=_exact('log10', math.log10, positive=True),
        floor=_integer_part(math.floor, ROUND_FLOOR),
        ceil=_integer_part(math.ceil, ROUND_CEILING),
        trunc=_integer_part(math.trunc, ROUND_DOWN),
        fabs=_fabs,
        factorial=_bounded(math.factorial, _log_factorial),
        comb=_bounded(math.comb, _log_comb),
        perm=_bounded(math.perm, _log_perm),
    )
    names.update({name: _full_precision(name, compute, arity) for name, (compute, arity) in trig.FUNCTIONS.items()})
    module = MathModule(**names, pow=wrap(math.pow))
    return Library(names, module, {**_BUILTINS, 'Decimal': Decimal})


@functools.wraps(math.log)
def _float_log_checked(x: Any, base: Any = None) -> Any:
    """math.log with decimal off, with log(x, 1) explained."""
    _check_log_base(x, base)
    with explained_errors(math.log, (x,) if base is None else (x, base)):
        return math.log(x) if base is None else math.log(x, base)


def float_library() -> Library:
    """Plain math, for when Decimal arithmetic is turned off (with the size checks on factorial etc.)."""
    names = {name: getattr(math, name) for name in _public_math_names() if name != 'pow'}
    names = {name: explaining_errors(obj) if callable(obj) else obj for name, obj in names.items()}
    names.update(
        factorial=_bounded(math.factorial, _log_factorial, decimal=False),
        comb=_bounded(math.comb, _log_comb, decimal=False),
        perm=_bounded(math.perm, _log_perm, decimal=False),
        log=_float_log_checked,
    )
    module = MathModule(**{name: getattr(math, name) for name in _public_math_names()})
    module.__dict__.update(names)
    return Library(names, module, {**_BUILTINS, 'Decimal': Decimal})


__all__ = ['FLOAT_MATH', 'FULL_PRECISION_FUNCTIONS', 'PRECISE_CONSTANTS', 'Library', 'precise_constant']
