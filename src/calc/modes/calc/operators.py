"""What calc-mode expressions use instead of Python's operators, subscripts and calls.

Decimal differs from int and float in ways that would surprise someone typing Python:

    - "//" and "%" truncate toward zero, where int and float floor: -7 // 2 is -3, not -4
    - it has no bitwise operators
    - it can't be a list index, a repetition count ("ab" * 3) or an argument where an int is needed
    - it can't be mixed with a float

So the engine rewrites "a // b" as "__arith__('//', a, b)", "x[i]" as "x[__idx__(i)]" and
"f(x)" as "__callf__(f, x)", calling the methods of one Operators object. Results follow Python's
semantics while staying exact Decimals. Where Decimal really can't do something (mixing with a
float, a negative number to a fractional power, ...), only that one operation or call is redone
with floats, and the reason is recorded so the result can be labelled. Nothing is evaluated
twice, so side effects and walrus assignments happen exactly once.
"""

import builtins
import math
import operator
from collections.abc import Callable, Iterable
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from typing import Any, Final

from ...display import check_fraction_size
from ...errors import CalcError, describe_error
from ...numbers import MAX_INT_BITS, MAX_INT_DIGITS
from .mathlib import as_index, check_int_size, floor_divmod, whole

ARITHMETIC: Final[dict[str, Callable[[Any, Any], Any]]] = {
    '+': operator.add,
    '-': operator.sub,
    '*': operator.mul,
    '/': operator.truediv,
    '//': operator.floordiv,
    '%': operator.mod,
    '**': operator.pow,
}

BITWISE: Final[dict[str, Callable[[Any, Any], Any]]] = {
    '&': operator.and_,
    '|': operator.or_,
    '^': operator.xor,
    '<<': operator.lshift,
    '>>': operator.rshift,
}

_SEQUENCES: Final = (str, bytes, bytearray, list, tuple)


class RunningTotal(Decimal):
    """The running total of sum mode, which the name "sum" refers to in calc mode.

    It's a Decimal, so "sum * 2" works, and calling it is the builtin sum(), so "sum([1, 2])",
    "map(sum, rows)" and "sorted(rows, key=sum)" still work too. Arithmetic on it gives plain
    Decimals.
    """

    __slots__ = ()

    def __call__(self, iterable: Iterable[Any], /, start: Any = 0) -> Any:
        return builtins.sum(iterable, start)


class Operators:
    """The helpers one Evaluator installs in its namespace.

    `fallback` is why floats had to be used, the first time that happened since it was last reset
    to None (the engine resets it for every line).

    max_repeat: the most items "ab" * n, [0] * n or range(n) may make, or None for no limit. The live
    preview sets one, so typing "[0] * 1000000000" or "sum(range(10**9))" doesn't build a list of a
    billion items, or add up a billion numbers, while you type.
    """

    def __init__(self, max_repeat: int | None = None) -> None:
        self.fallback: str | None = None
        self.max_repeat = max_repeat

    def _note(self, error: BaseException) -> None:
        if self.fallback is None:
            self.fallback = ': '.join(describe_error(error))

    # --- arithmetic --------------------------------------------------------------------------

    def arithmetic(self, symbol: str, a: Any, b: Any) -> Any:
        """`a <symbol> b` for + - * / // % **."""
        try:
            if symbol in ('//', '%') and (pair := _decimal_pair(a, b)) is not None:
                q, r = floor_divmod(*pair)
                return q if symbol == '//' else r
            if symbol == '*':
                a, b = _repetition_count(a, b)
                if self.max_repeat is not None:
                    _check_repetition(a, b, self.max_repeat)
            elif symbol == '**':
                _check_int_power(a, b)
            result = ARITHMETIC[symbol](a, b)
        except (TypeError, InvalidOperation) as error:
            return self._mixed(ARITHMETIC[symbol], a, b, error)
        if type(result) is int:
            # ints (decimal off, or int() values) multiply quickly however long they get, but a result over
            # the limit takes seconds or minutes to show, in a single C call that Ctrl+C can't stop
            check_int_size(result)
        return result

    def divmod(self, a: Any, b: Any, /) -> Any:
        """The builtin divmod(), with Python's floor semantics for Decimals too."""
        try:
            if (pair := _decimal_pair(a, b)) is not None:
                return floor_divmod(*pair)
            return divmod(a, b)
        except (TypeError, InvalidOperation) as error:
            return self._mixed(divmod, a, b, error)

    def power(self, base: Any, exp: Any, mod: Any = None) -> Any:
        """The builtin pow(): like **, and exact with whole Decimals for pow(base, exp, mod)."""
        if mod is None:
            return self.arithmetic('**', base, exp)
        ints = [as_index(x) for x in (base, exp, mod)]
        if any(isinstance(x, Decimal) for x in (base, exp, mod)) and all(type(x) is int for x in ints):
            return Decimal(pow(*ints))
        return pow(base, exp, mod)

    def _mixed(self, fn: Callable[[Any, Any], Any], a: Any, b: Any, error: Exception) -> Any:
        """Redo an operation Decimal couldn't do; if that fails too, raise the original error.

        - a Decimal with a Fraction: the Decimal becomes an exact Fraction, so nothing is lost
        - a Decimal with a float or complex, or an operation Decimal can't do such as (-8)**(1/3):
          the Decimals become floats, and the fallback is noted
        """
        operands = (a, b)
        if isinstance(error, TypeError) and any(isinstance(x, Fraction) for x in operands):
            for x in operands:
                if isinstance(x, Decimal):
                    check_fraction_size(x)  # Fraction(1E-10000000) would build a ten-million-digit int
            converted = [Fraction(x) if isinstance(x, Decimal) and x.is_finite() else x for x in operands]
            exact = True
        elif isinstance(error, InvalidOperation) or any(isinstance(x, (float, complex)) for x in operands):
            converted = [float(x) if isinstance(x, Decimal) and not x.is_snan() else x for x in operands]
            exact = False
        else:
            raise error
        if converted[0] is a and converted[1] is b:
            raise error  # nothing to convert, so trying again would only fail the same way
        try:
            result = fn(converted[0], converted[1])
        except Exception:  # noqa: BLE001 - the original error is the one worth reporting
            raise error from None
        if not exact:
            self._note(error)
        return result

    # --- bitwise -----------------------------------------------------------------------------

    @staticmethod
    def bitwise(symbol: str, left: Any, right: Any) -> Any:
        """`left <symbol> right`, where whole Decimals take part as integers and the result is a Decimal.

        Anything else gets Python's own operator, so sets ("{1, 2} & {2}") and ints behave as usual.
        """
        fn = BITWISE[symbol]
        a, b = as_index(left), as_index(right)
        if symbol == '<<' and type(a) is int and type(b) is int and a and b > MAX_INT_BITS - a.bit_length():
            raise CalcError(f'The result would have more than {MAX_INT_DIGITS:,} digits')
        if (a is not left or b is not right) and isinstance(a, int) and isinstance(b, int):
            return Decimal(fn(a, b))
        return fn(left, right)

    @staticmethod
    def invert(value: Any) -> Any:
        """`~value`, for whole Decimals as well as ints."""
        as_int = as_index(value)
        if as_int is not value and isinstance(as_int, int):
            return Decimal(~as_int)
        return ~value

    # --- subscripts and calls ----------------------------------------------------------------

    @staticmethod
    def index(value: Any) -> Any:
        """A subscript or slice bound: "[10, 20, 30][1]" and "'hello'[1:3]" need ints, not Decimals."""
        return as_index(value)

    def call(self, function: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Any:
        """Call `function`. If it rejects Decimal arguments with a TypeError, call it once more with
        them as ints (when whole) or floats, so "Fraction(1, 3)" and "random.randint(1, 6)" work.

        Only the call is repeated, never the rest of the line, and only for functions that didn't
        come from the calc prompt: a lambda typed there expects Decimals. Decimals one level inside
        a list or tuple argument are converted too, for the likes of sum([0.5, random.random()]).
        The fallback is noted only when a Decimal that isn't whole had to become a float.
        """
        if function is int and args and isinstance(args[0], Decimal) and whole(args[0]) is None:
            _check_int_conversion(args[0])
        if function is range and self.max_repeat is not None:
            _check_range(args, self.max_repeat)
        try:
            return function(*args, **kwargs)
        except TypeError as error:
            if _typed_at_prompt(function):
                raise
            new_args = [_plain_argument(arg) for arg in args]
            new_kwargs = {key: _plain_argument(arg) for key, arg in kwargs.items()}
            unchanged = all(new is old for new, old in zip(new_args, args, strict=True)) and all(
                new_kwargs[key] is kwargs[key] for key in kwargs
            )
            if unchanged:
                raise
            try:
                result = function(*new_args, **new_kwargs)
            except Exception:  # noqa: BLE001 - the original error is the one worth reporting
                raise error from None
            if any(_has_inexact(arg) for arg in (*args, *kwargs.values())):
                self._note(error)
            return result


# --------------------------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------------------------


def _decimal_pair(a: Any, b: Any) -> tuple[Decimal, Decimal] | None:
    """Both operands as Decimals, when one is a Decimal and the other a Decimal or an int (not a bool)."""
    if not (isinstance(a, Decimal) or isinstance(b, Decimal)):
        return None
    if not all(isinstance(x, Decimal) or type(x) is int for x in (a, b)):
        return None
    return Decimal(a), Decimal(b)


def _repetition_count(a: Any, b: Any) -> tuple[Any, Any]:
    """'ab' * 3 and [0] * 3: the count has to be an int."""
    if isinstance(a, _SEQUENCES) and isinstance(b, Decimal):
        return a, as_index(b)
    if isinstance(b, _SEQUENCES) and isinstance(a, Decimal):
        return as_index(a), b
    return a, b


def _check_repetition(a: Any, b: Any, limit: int) -> None:
    for sequence, count in ((a, b), (b, a)):
        if isinstance(sequence, _SEQUENCES) and type(count) is int and len(sequence) * count > limit:
            raise CalcError(f'The result would have more than {limit:,} items')


def _check_range(args: tuple[Any, ...], limit: int) -> None:
    """Refuse a range of more than `limit` items (in the preview)."""
    try:
        items = len(range(*(as_index(arg) for arg in args)))
    except OverflowError:
        items = limit + 1
    except TypeError, ValueError:
        return  # let range() itself report it
    if items > limit:
        raise CalcError(f'The result would have more than {limit:,} items')


def _check_int_power(a: Any, b: Any) -> None:
    """Refuse int ** int results too large to work with. (Decimal powers are rounded, so they're fine.)"""
    if type(a) is int and type(b) is int and b > 0 and abs(a) > 1 and b * math.log2(abs(a)) > MAX_INT_BITS:
        raise CalcError(f'The result would have more than {MAX_INT_DIGITS:,} digits')


def _check_int_conversion(value: Decimal) -> None:
    """int() of a huge whole Decimal would build an int with billions of digits, uninterruptibly."""
    if value.is_finite() and value.adjusted() >= MAX_INT_DIGITS:
        raise CalcError(f'{value} has too many digits to convert to an int (the limit is {MAX_INT_DIGITS:,})')


def _typed_at_prompt(function: Any) -> bool:
    code = getattr(function, '__code__', None)
    return code is not None and code.co_filename == '<input>'


def _plain(value: Any) -> Any:
    """A Decimal as an int (when whole) or a float; anything else unchanged."""
    if not isinstance(value, Decimal) or value.is_snan():
        return value
    integer = whole(value)
    return integer if integer is not None else float(value)


def _plain_argument(value: Any) -> Any:
    if isinstance(value, Decimal):
        return _plain(value)
    if type(value) in (list, tuple) and any(isinstance(item, Decimal) for item in value):
        return type(value)(_plain(item) for item in value)
    return value


def _is_inexact(value: Any) -> bool:
    """True for a Decimal that loses something as a float (it isn't a whole number)."""
    return isinstance(value, Decimal) and whole(value) is None


def _has_inexact(value: Any) -> bool:
    if type(value) in (list, tuple):
        return any(_is_inexact(item) for item in value)
    return _is_inexact(value)


__all__ = ['ARITHMETIC', 'BITWISE', 'Operators', 'RunningTotal', 'check_int_size']
