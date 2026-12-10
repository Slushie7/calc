"""A property test: calc mode's arithmetic on random operands, against exact Fractions.

Needs hypothesis (pip install hypothesis); skipped without it.
"""

from collections.abc import Iterator
from fractions import Fraction
from typing import Any

import pytest
from helpers import value_of

from calc.modes.calc.engine import Evaluator
from calc.settings import Settings

pytest.importorskip('hypothesis')

from hypothesis import given, settings, strategies


def _operands() -> Any:
    """Decimal-sized numbers as typed: up to 6 digits before the point and 3 after, either sign."""
    return strategies.builds(
        lambda whole, frac, places, negative: (
            ('-' if negative else '') + str(whole) + (f'.{frac:0{places}d}' if places else '')
        ),
        strategies.integers(0, 999_999),
        strategies.integers(0, 999),
        strategies.integers(0, 3),
        strategies.booleans(),
    ).filter(lambda text: len(text.lstrip('-').split('.')[-1]) <= 3)


@pytest.fixture(scope='module')
def shared_engine() -> Iterator[Evaluator]:
    yield Evaluator(Settings(clipboard=False))


@settings(max_examples=300, deadline=None)
@given(a=_operands(), b=_operands())
def test_arithmetic_matches_fractions(shared_engine: Evaluator, a: str, b: str) -> None:
    fa, fb = Fraction(a), Fraction(b)
    for symbol, exact in (('+', fa + fb), ('-', fa - fb), ('*', fa * fb)):
        assert Fraction(value_of(shared_engine, f'({a}) {symbol} ({b})')) == exact  # exact at 28 digits
    if fb:
        assert Fraction(value_of(shared_engine, f'({a}) // ({b})')) == fa // fb
        assert Fraction(value_of(shared_engine, f'({a}) % ({b})')) == fa % fb
        quotient = Fraction(value_of(shared_engine, f'({a}) / ({b})'))
        assert abs(quotient - fa / fb) <= abs(fa / fb) * Fraction(1, 10**27)
    rounded = value_of(shared_engine, f'round({a}, 1)')
    assert Fraction(rounded) == round(fa, 1)
