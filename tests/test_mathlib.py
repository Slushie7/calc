import math
from decimal import Decimal, localcontext

import pytest

from calc.modes.calc import mathlib
from calc.modes.calc.operators import Operators

D = Decimal


def reference_pi(digits: int) -> Decimal:
    """The recipe from the decimal module's documentation: slow, but an independent check."""
    with localcontext(prec=digits + 2):
        lasts, t, s, n, na, d, da = D(0), D(3), D(3), 1, 0, 0, 24
        while s != lasts:
            lasts = s
            n, na = n + na, na + 8
            d, da = d + da, da + 32
            t = (t * n) / d
            s += t
    with localcontext(prec=digits):
        return +s


@pytest.mark.parametrize('digits', [1, 2, 15, 28, 50, 333, 1000])
def test_pi_matches_an_independent_method(digits: int) -> None:
    assert mathlib.precise_constant('pi', digits) == reference_pi(digits)


def test_tau_and_e() -> None:
    assert mathlib.precise_constant('tau', 30) == D('6.28318530717958647692528676656')
    assert mathlib.precise_constant('e', 30) == D('2.71828182845904523536028747135')


def test_every_public_math_name_is_available() -> None:
    library = mathlib.decimal_library()
    public = {name for name in dir(math) if not name.startswith('_')}
    assert public - {'pow'} <= set(library.math_names)
    assert public <= set(vars(library.module))  # math.pow is still reachable as math.pow


def test_wrapped_functions_return_decimals() -> None:
    names = mathlib.decimal_library().math_names
    for call in (names['sin'](D(1)), names['hypot'](D(3), D(4)), names['factorial'](D(5)), names['comb'](D(5), D(2))):
        assert isinstance(call, Decimal)
    assert names['isfinite'](D(1)) is True
    assert names['modf'](D('2.5')) == (D('0.5'), D(2))


def test_full_precision_functions() -> None:
    names = mathlib.decimal_library().math_names
    with localcontext(prec=40):
        assert names['sqrt'](D(2)) == D('1.414213562373095048801688724209698078570')
        assert names['log'](D(10)) == D('2.302585092994045684017991454684364207601')
        assert names['exp'](D(1)) == D('2.718281828459045235360287471352662497757')
        assert names['log'](D(1024), D(2)) == 10


def test_float_fallback_reports_the_usual_errors() -> None:
    names = mathlib.decimal_library().math_names
    with pytest.raises(ValueError, match="sqrt\\(\\) needs a number that isn't negative, not -1"):
        names['sqrt'](D(-1))
    with pytest.raises(ValueError, match="log\\(5, 1\\) isn't defined: log\\(\\) can't use 1 as a base"):
        names['log'](D(5), D(1))  # (2.5 review PDF B18: this was an unexplained ZeroDivisionError)


def test_float_library_is_plain_math() -> None:
    library = mathlib.float_library()
    # (wrapped only so their errors say which function and number: "sqrt() needs ..., not -1")
    assert library.math_names['sqrt'].__wrapped__ is math.sqrt
    assert library.module.sqrt is library.math_names['sqrt'] and library.math_names['sqrt'](4) == 2.0
    assert library.math_names['pi'] == math.pi
    assert library.module.pow is math.pow
    # the integer functions are only wrapped to refuse enormous results
    assert library.math_names['factorial'](5) == 120 and isinstance(library.math_names['factorial'](5), int)


def test_int_builtins_accept_whole_decimals_only() -> None:
    hex_ = mathlib.decimal_library().extras['hex']
    assert hex_(D(255)) == '0xff'
    with pytest.raises(TypeError):
        hex_(D('2.5'))


def test_bitwise_helpers() -> None:
    ops = Operators()
    assert ops.bitwise('&', D(12), D(10)) == D(8)
    assert isinstance(ops.bitwise('&', D(12), D(10)), Decimal)
    assert ops.bitwise('<<', D(1), 4) == D(16)
    assert ops.bitwise('&', 12, 10) == 8 and isinstance(ops.bitwise('&', 12, 10), int)
    assert ops.bitwise('|', {1}, {2}) == {1, 2}
    assert ops.bitwise('^', True, True) is False
    assert ops.invert(D(0)) == D(-1)
    with pytest.raises(TypeError):
        ops.bitwise('&', D('1.5'), D(1))
