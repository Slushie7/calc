from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest

from calc.modes.calc.numfmt import clean_decimal, format_value
from calc.settings import Settings

D = Decimal


@pytest.mark.parametrize(
    ('value', 'expected'),
    [
        (D('1.500'), '1.5'),
        (D('2.000'), '2'),
        (D('100'), '100'),
        (D('0.000'), '0'),
        (D('-0'), '0'),
        (D('-0.0'), '0'),
        (D('5E+3'), '5000'),
        (D('1.50E+5'), '150000'),
        (D('1E+30'), '1E+30'),  # more integer digits than the precision: keeps its exponent
        (D(10**30), '1000000000000000000000000000000'),  # exact integer: written out in full
        (D('1E-30'), '1E-30'),
        (D('1.2345678901234567890123456789012345'), '1.2345678901234567890123456789012345'),  # never rounded
        (D('NaN'), 'NaN'),
        (D('-Infinity'), '-Infinity'),
    ],
)
def test_clean_decimal(value: Decimal, expected: str) -> None:
    assert str(clean_decimal(value, 28)) == expected


def fmt(value: Any, **overrides: Any) -> str:
    return format_value(value, replace(Settings(), **overrides))


@pytest.mark.parametrize(
    ('value', 'overrides', 'expected'),
    [
        # every Decimal result used to print a "Failed to format number" warning
        (D('5000'), {}, '5000'),
        (D('1234567.5'), {'commas': True}, '1,234,567.5'),
        (D('-1234567'), {'commas': True}, '-1,234,567'),
        (D('1.2E+30'), {'commas': True}, '1.2E+30'),
        (D('1.5'), {'pad': 4}, '0001.5'),
        (D('-7'), {'pad': 3}, '-007'),
        (D(1234), {'pad': 6, 'commas': True}, '001,234'),
        # binary and hex used to fail for every Decimal, and never showed the 0b/0x the help promised
        (D(45), {'display_format': 'bin', 'pad': 8}, '0b00101101'),
        (D(45), {'display_format': 'bin'}, '0b101101'),
        (D(255), {'display_format': 'hex'}, '0xFF'),
        (D(-255), {'display_format': 'hex', 'pad': 4}, '-0x00FF'),
        (D(65535), {'display_format': 'hex', 'commas': True}, '0xFFFF'),
        (D(2**20), {'display_format': 'hex', 'commas': True}, '0x10_0000'),
        (D(45), {'display_format': 'bin', 'commas': True}, '0b10_1101'),
        (D('2.5'), {'display_format': 'hex'}, '2.5'),  # not whole: shown in decimal
        (D('1E+3'), {'display_format': 'hex'}, '0x3E8'),
        (8.0, {'display_format': 'bin'}, '0b1000'),
        (12, {'display_format': 'hex'}, '0xC'),
        # other types
        (True, {}, 'True'),  # used to show as 1
        (True, {'display_format': 'hex'}, 'True'),
        (None, {}, 'None'),
        (0.30000000000000004, {}, '0.30000000000000004'),
        (1234567.5, {'commas': True}, '1,234,567.5'),
        (float('inf'), {}, 'inf'),
        ('text', {}, 'text'),
        # containers show their numbers plainly instead of as Decimal('...')
        ([D(1), D('2.50')], {}, '[1, 2.5]'),
        ((D(3), D(1)), {}, '(3, 1)'),
        ((D(3),), {}, '(3,)'),
        ({D(1): 'a'}, {}, "{1: 'a'}"),
        (set(), {}, 'set()'),
        ([D(1000), D(2000)], {'commas': True}, '[1000, 2000]'),  # "[1,000, 2,000]" would be ambiguous
        ([D(255)], {'display_format': 'hex'}, '[0xFF]'),
    ],
)
def test_format_value(value: Any, overrides: dict[str, Any], expected: str) -> None:
    assert fmt(value, **overrides) == expected


def test_huge_ints() -> None:
    assert fmt(10**5000) == '1' + '0' * 5000  # str() refuses ints this long


@pytest.mark.parametrize(
    ('value', 'expected'),
    [
        (D(4700), '4.7k'),
        (D('2.2E-7'), '220n'),
        (D(0), '0'),
        (D(1), '1'),
        (D(999), '999'),
        (D(1000), '1k'),
        (D(-1500), '-1.5k'),
        (D('1E+5'), '100k'),
        (D('0.5'), '500m'),
        (D('0.0000047'), '4.7u'),  # "u", so it can be typed back in
        (D(5) * 10**24, '5Y'),
        (D('1E-24'), '1y'),
        (D('1E+27'), '1000000000000000000000000000'),  # beyond the prefixes: shown as by default
        (D('1E+30'), '1E+30'),
        (D('1E-27'), '1E-27'),
        (D(2) ** 100, '1.267650600228229401496703205E+30'),  # rounded: never written out with fake zeros
        (D('1234.567890123456789012345679'), '1.234567890123456789012345679k'),
        (1.5e-9, '1.5n'),
        (12, '12'),
        (float('inf'), 'inf'),
        (D('NaN'), 'NaN'),
        ([D(4700), D(3)], '[4.7k, 3]'),
    ],
)
def test_engineering_format(value: Any, expected: str) -> None:
    assert fmt(value, display_format='eng') == expected


def test_containers_that_contain_themselves() -> None:
    # used to recurse until Python gave up, printing a 1,000-frame traceback
    z: list[Any] = [Decimal(1)]
    z.append(z)
    assert format_value(z, Settings()) == '[1, [...]]'
    d: dict[str, Any] = {'a': Decimal('1.50')}
    d['self'] = d
    assert format_value(d, Settings()) == "{'a': 1.5, 'self': {...}}"
    shared = [Decimal(2)]
    assert format_value([shared, shared], Settings()) == '[[2], [2]]'  # repeated, but not a cycle


@pytest.mark.parametrize(
    ('display_format', 'value', 'expected'),
    [('bin', Decimal('2.5'), '2.5'), ('hex', Decimal(255), '0xFF'), ('eng', Decimal('1E+40'), '1E+40')],
)
def test_formats_fall_back_to_decimal_where_they_dont_apply(display_format: Any, value: Any, expected: str) -> None:
    assert format_value(value, Settings(display_format=display_format)) == expected
