"""Helpers for embedded work (#20): building masks, reading and setting bit fields, byte swaps and
two's complement.

They take whole numbers (Decimal, int, or a whole float) and give whole numbers back: Decimals in
decimal mode, ints with decimal off.
"""

from collections.abc import Callable
from decimal import Decimal
from typing import Any, Final

from ...errors import CalcError
from ...numbers import MAX_INT_BITS, MAX_INT_DIGITS, int_text, whole_number

type Number = Decimal | int


def _whole(value: Any, function: str, what: str = 'x') -> int:
    """`value` as an int, or CalcError if it isn't a whole number (or is too large to work with)."""
    integer = whole_number(value)
    if integer is not None:
        return integer
    if isinstance(value, Decimal) and value.is_finite() and value == value.to_integral_value():
        raise CalcError(f'{function}() is limited to numbers of up to {MAX_INT_DIGITS:,} digits')
    shown = str(value) if isinstance(value, Decimal) else repr(value)
    raise CalcError(f'{function}() needs a whole number for {what}, not {shown}')


def _bit_count(value: Any, function: str, what: str = 'bits') -> int:
    """A bit position or a number of bits: 0 or more, and not absurdly large."""
    n = _whole(value, function, what)
    if n < 0:
        raise CalcError(f'{function}() needs {what} to be 0 or more, not {n}')
    if n > MAX_INT_BITS:
        raise CalcError(f'{function}() is limited to {MAX_INT_BITS:,} bits')
    return n


class BitHelpers:
    """The helpers for one kind of arithmetic: `result` turns an int into what that arithmetic uses."""

    def __init__(self, result: Callable[[int], Number]) -> None:
        self.result = result

    def entries(self) -> dict[str, Callable[..., Any]]:
        return {
            'bit': self.bit,
            'bits': self.bits,
            'field': self.field,
            'setfield': self.setfield,
            'bswap16': self.bswap16,
            'bswap32': self.bswap32,
            'bswap64': self.bswap64,
            'signed': self.signed,
            'unsigned': self.unsigned,
        }

    def bit(self, n: Any) -> Number:
        """1 << n: bit(3) | bit(5) is 40."""
        return self.result(1 << _bit_count(n, 'bit', 'n'))

    def bits(self, x: Any) -> list[Number]:
        """Which bits of x are set, highest first: bits(0x29) is [5, 3, 0]."""
        value = _whole(x, 'bits')
        if value < 0:
            raise CalcError('bits() needs x to be 0 or more; for a negative number use bits(unsigned(x, 32))')
        return [self.result(i) for i in range(value.bit_length() - 1, -1, -1) if value >> i & 1]

    def field(self, x: Any, lo: Any, hi: Any) -> Number:
        """Bits lo to hi of x (both included), as a number: field(0xA5, 4, 7) is 10."""
        value = _whole(x, 'field')
        low, high = _span('field', lo, hi)
        return self.result(value >> low & (1 << (high - low + 1)) - 1)

    def setfield(self, x: Any, lo: Any, hi: Any, v: Any) -> Number:
        """x with bits lo to hi replaced by v: setfield(0xA5, 4, 7, 3) is 0x35."""
        value = _whole(x, 'setfield')
        low, high = _span('setfield', lo, hi)
        new = _whole(v, 'setfield', 'v')
        size = high - low + 1
        if not 0 <= new < 1 << size:
            raise CalcError(
                f"setfield(): {_short(new)} doesn't fit in bits {low} to {high} ({size} bits: 0 to {(1 << size) - 1})"
            )
        mask = ((1 << size) - 1) << low
        return self.result(value & ~mask | new << low)

    def bswap16(self, x: Any) -> Number:
        """x with its 2 bytes in reverse order: bswap16(0x1234) is 0x3412."""
        return self._bswap(x, 16)

    def bswap32(self, x: Any) -> Number:
        """x with its 4 bytes in reverse order."""
        return self._bswap(x, 32)

    def bswap64(self, x: Any) -> Number:
        """x with its 8 bytes in reverse order."""
        return self._bswap(x, 64)

    def _bswap(self, x: Any, width: int) -> Number:
        function = f'bswap{width}'
        value = _whole(x, function)
        if not 0 <= value < 1 << width:
            raise CalcError(
                f"{function}() needs a number from 0 to 0x{'F' * (width // 4)}, which {_short(value)} isn't"
            )
        return self.result(int.from_bytes(value.to_bytes(width // 8, 'big'), 'little'))

    def signed(self, x: Any, bits: Any) -> Number:
        """x read as a two's-complement number of that many bits: signed(0xFFF6, 16) is -10."""
        value, size = _register('signed', x, bits)
        unsigned = value % (1 << size)
        return self.result(unsigned - (1 << size) if unsigned >> (size - 1) else unsigned)

    def unsigned(self, x: Any, bits: Any) -> Number:
        """The bit pattern of x in that many bits, as a number: unsigned(-10, 16) is 65526."""
        value, size = _register('unsigned', x, bits)
        return self.result(value % (1 << size))


def _span(function: str, lo: Any, hi: Any) -> tuple[int, int]:
    low, high = _bit_count(lo, function, 'lo'), _bit_count(hi, function, 'hi')
    if low > high:
        raise CalcError(f'{function}() needs lo to be no more than hi, not {low} and {high}')
    return low, high


def _register(function: str, x: Any, bits: Any) -> tuple[int, int]:
    """x and a register size, checked: x must fit that size, as a signed or an unsigned number."""
    value = _whole(x, function)
    size = _bit_count(bits, function)
    if size == 0:
        raise CalcError(f'{function}() needs at least 1 bit')
    if not -(1 << (size - 1)) <= value < 1 << size:
        raise CalcError(f"{function}(): {_short(value)} doesn't fit in {size} bits")
    return value, size


def _short(value: int) -> str:
    """A number for an error message: in full, or its length if it's long."""
    return int_text(value) if value.bit_length() <= 128 else f'a {len(int_text(abs(value))):,}-digit number'


DECIMAL_BITS: Final = BitHelpers(Decimal)
INT_BITS: Final = BitHelpers(int)
