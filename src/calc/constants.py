"""pi, tau and e to any number of digits, for every mode: calc mode's constants and trigonometry, and
convert mode's radian (180/pi degrees)."""

import functools
import math
from decimal import MAX_EMAX, MIN_EMIN, Decimal, localcontext
from typing import Final

_GUARD_DIGITS: Final = 10


@functools.lru_cache(maxsize=4)
def _pi_unrounded(digits: int) -> Decimal:
    """Pi to `digits` + 10 significant digits: the Chudnovsky series, summed by binary splitting.

    Each term adds about 14 digits; 100,000 digits take a couple of seconds. pi and tau are both
    rounded from this, so asking for one after the other doesn't compute the series twice.
    """
    c3_24 = 640320**3 // 24

    def split(a: int, b: int) -> tuple[int, int, int]:
        if b - a == 1:
            if a == 0:
                p = q = 1
            else:
                p = (6 * a - 5) * (2 * a - 1) * (6 * a - 1)
                q = a * a * a * c3_24
            t = p * (13591409 + 545140134 * a)
            return p, q, -t if a % 2 else t
        middle = (a + b) // 2
        p1, q1, t1 = split(a, middle)
        p2, q2, t2 = split(middle, b)
        return p1 * p2, q1 * q2, q2 * t1 + p1 * t2

    _, q, t = split(0, digits // 14 + 2)
    with localcontext(prec=digits + _GUARD_DIGITS, Emax=MAX_EMAX, Emin=MIN_EMIN):
        return Decimal(426880) * Decimal(10005).sqrt() * Decimal(q) / Decimal(t)


def _e(digits: int) -> Decimal:
    """e to `digits` significant digits: the series 1/0! + 1/1! + 1/2! + ..., summed by binary splitting.

    Decimal(1).exp() gets steeply slower with precision (about 2 minutes for 50,000 digits); this
    takes about as long as pi.
    """
    # enough terms that the first one left out, 1/n!, is below the last digit wanted
    terms = 2
    while math.lgamma(terms + 1) / math.log(10) < digits + _GUARD_DIGITS:
        terms += 1 + terms // 8

    def split(a: int, b: int) -> tuple[int, int]:
        """(p, q) with p/q = 1/(a+1) + 1/((a+1)(a+2)) + ... + 1/((a+1)...b), and q = (a+1)...b."""
        if b - a == 1:
            return 1, b
        middle = (a + b) // 2
        p1, q1 = split(a, middle)
        p2, q2 = split(middle, b)
        return p1 * q2 + p2, q1 * q2

    p, q = split(0, terms)
    with localcontext(prec=digits + _GUARD_DIGITS, Emax=MAX_EMAX, Emin=MIN_EMIN):
        value = 1 + Decimal(p) / Decimal(q)
    with localcontext(prec=digits):
        return +value


@functools.lru_cache(maxsize=16)
def precise_constant(name: str, digits: int) -> Decimal:
    """pi, tau or e to `digits` significant digits, each rounded once."""
    if name == 'e':
        return _e(digits)
    if name not in ('pi', 'tau'):
        raise KeyError(name)
    pi = _pi_unrounded(digits)
    with localcontext(prec=digits):
        return +pi if name == 'pi' else pi * 2
