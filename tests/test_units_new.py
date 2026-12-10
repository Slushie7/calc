"""The eight kinds of unit added in 2.4 (#42): one conversion for each unit, against its definition."""

from fractions import Fraction

import pytest

from calc.errors import CalcError
from calc.modes.convert import ConvertMode
from calc.modes.convert.units import UNITS, convert, find_unit
from calc.settings import Settings
from calc.style import strip_ansi

F = Fraction
NEW_KINDS = ('area', 'energy', 'power', 'pressure', 'data', 'angle', 'frequency', 'force')

# (amount, unit, target, exact result): every new unit appears at least once
CONVERSIONS = [
    # area
    (1, 'm²', 'cm²', F(10_000)),
    (1, 'cm2', 'mm2', F(100)),
    (1, 'km²', 'ha', F(100)),
    (1, 'ha', 'm²', F(10_000)),
    (1, 'sq ft', 'sq in', F(144)),
    (1, 'yd²', 'ft²', F(9)),
    (1, 'mi²', 'acre', F(640)),
    (1, 'acre', 'm²', F('4046.8564224')),
    (1, 'in²', 'cm²', F('6.4516')),
    # energy
    (1, 'kJ', 'J', F(1000)),
    (1, 'MJ', 'kJ', F(1000)),
    (1, 'Wh', 'J', F(3600)),
    (1, 'kWh', 'MJ', F('3.6')),
    (1, 'MWh', 'kWh', F(1000)),
    (1, 'cal', 'J', F('4.184')),
    (1, 'kcal', 'cal', F(1000)),
    (1, 'Cal', 'kJ', F('4.184')),  # the food Calorie
    (1, 'BTU', 'J', F('1055.05585262')),
    (1, 'eV', 'J', F('1.602176634e-19')),
    # power
    (1, 'kW', 'W', F(1000)),
    (1, 'MW', 'kW', F(1000)),
    (1000, 'mW', 'W', F(1)),
    (1, 'hp', 'W', F('745.69987158227022')),  # 550 ft·lbf/s
    (1, 'metric hp', 'W', F('735.49875')),
    (1, 'BTU/h', 'W', F('1055.05585262') / 3600),
    # pressure
    (1, 'kPa', 'Pa', F(1000)),
    (1, 'MPa', 'kPa', F(1000)),
    (1, 'bar', 'kPa', F(100)),
    (1, 'mbar', 'Pa', F(100)),
    (1, 'atm', 'Pa', F(101325)),
    (760, 'torr', 'atm', F(1)),
    (1, 'mmHg', 'Pa', F('133.322387415')),
    (1, 'inHg', 'mmHg', F('25.4')),
    (1, 'psi', 'Pa', F('0.45359237') * F('9.80665') / F('0.0254') ** 2),
    # data size
    (8, 'bit', 'B', F(1)),
    (1, 'kbit', 'bit', F(1000)),
    (1, 'Mbit', 'kbit', F(1000)),
    (1, 'Gbit', 'Mbit', F(1000)),
    (1, 'kB', 'B', F(1000)),
    (1, 'KB', 'B', F(1000)),  # KB is 1,000 bytes too
    (1, 'MB', 'kB', F(1000)),
    (1, 'GB', 'MB', F(1000)),
    (1, 'TB', 'GB', F(1000)),
    (1, 'PB', 'TB', F(1000)),
    (1, 'KiB', 'B', F(1024)),
    (1, 'MiB', 'KiB', F(1024)),
    (1, 'GiB', 'MiB', F(1024)),
    (1, 'TiB', 'GiB', F(1024)),
    (1, 'PiB', 'TiB', F(1024)),
    (1, 'GiB', 'MB', F('1073.741824')),
    # angle
    (1, 'turn', 'deg', F(360)),
    (1, '°', 'arcmin', F(60)),
    (1, 'arcmin', 'arcsec', F(60)),
    (100, 'grad', 'deg', F(90)),
    # frequency
    (1, 'kHz', 'Hz', F(1000)),
    (1, 'MHz', 'kHz', F(1000)),
    (1, 'GHz', 'MHz', F(1000)),
    (3000, 'rpm', 'Hz', F(50)),
    # force
    (1, 'kN', 'N', F(1000)),
    (1, 'kgf', 'N', F('9.80665')),
    (1, 'lbf', 'N', F('4.4482216152605')),
    (16, 'ozf', 'lbf', F(1)),
    (1, 'N', 'dyn', F(100_000)),
]


@pytest.mark.parametrize(('amount', 'source', 'target', 'expected'), CONVERSIONS)
def test_conversion(amount: int, source: str, target: str, expected: Fraction) -> None:
    from_unit, to_unit = find_unit(source), find_unit(target)
    assert from_unit is not None and to_unit is not None
    assert convert(F(amount), from_unit, to_unit) == expected


def test_every_new_unit_is_tested() -> None:
    tested = {find_unit(name) for _, source, target, _ in CONVERSIONS for name in (source, target)}
    for unit in UNITS:
        if unit.category in NEW_KINDS and unit.symbol != 'rad':
            assert unit in tested, unit.symbol


def test_radians() -> None:
    # 180/π can't be exact: π is taken to 60 digits, which is exact to far more than 28
    mode = ConvertMode(Settings())
    output = mode.evaluate('180 deg to rad')
    assert output is not None
    assert strip_ansi(output.text) == '180 deg = 3.141592653589793238462643383 rad'
    output = mode.evaluate('1 rad to deg')
    assert output is not None
    assert strip_ansi(output.text) == '1 rad = 57.29577951308232087679815481 deg'


@pytest.mark.parametrize(
    ('text', 'symbol'),
    [('MB', 'MB'), ('Mb', 'Mbit'), ('mW', 'mW'), ('MW', 'MW'), ('cal', 'cal'), ('Cal', 'kcal'), ('kN', 'kN')],
)
def test_exact_case_wins(text: str, symbol: str) -> None:
    unit = find_unit(text)
    assert unit is not None and unit.symbol == symbol


@pytest.mark.parametrize(
    ('line', 'message'),
    [
        ('5 mb to kB', '"mb" could be Mbit (megabit) or MB (megabyte)'),
        ('5 kb to B', '"kb" could be kbit (kilobit) or kB (kilobyte)'),
        ('5 mw to W', '"mw" could be mW (milliwatt) or MW (megawatt)'),
        ('5 KN to N', '"KN" could be kn (knot) or kN (kilonewton)'),
        ('5 CAL to J', '"CAL" could be cal (calorie) or kcal (kilocalorie)'),
    ],
)
def test_ambiguous_case_is_an_error(line: str, message: str) -> None:
    mode = ConvertMode(Settings())
    with pytest.raises(CalcError, match=message.replace('(', r'\(').replace(')', r'\)')):
        mode.evaluate(line)


@pytest.mark.parametrize(
    ('line', 'expected'),
    [
        ('90° to rad', '90 deg = 1.570796326794896619231321692 rad'),
        ('5 ft2 to in2', '5 ft² = 720 in²'),
        ('100 Mbit to MB', '100 Mbit = 12.5 MB'),
        ('2000 Cal to kJ', '2000 kcal = 8368 kJ'),
        ('1 atm to psi', '1 atm = 14.69594877551344872550347216 psi'),
    ],
)
def test_in_the_mode(line: str, expected: str) -> None:
    output = ConvertMode(Settings()).evaluate(line)
    assert output is not None
    assert strip_ansi(output.text) == expected


def test_kinds_and_units_lists_include_the_new_kinds(capsys: pytest.CaptureFixture[str]) -> None:
    from helpers import run

    from calc.app import App

    app = App(Settings(), copier=lambda text: None)
    out = run(app, capsys, 'convert', 'kinds')
    for kind in NEW_KINDS:
        assert kind in out
    assert 'KiB' in run(app, capsys, 'units data')
