from decimal import Decimal
from fractions import Fraction

import pytest

from calc.display import Request
from calc.errors import CalcError
from calc.modes.convert import ConvertMode
from calc.modes.convert.units import CATEGORIES, UNITS, Unit, case_matches, convert, find_unit, settle_kinds, units_in
from calc.settings import Settings
from calc.style import strip_ansi


@pytest.fixture
def mode() -> ConvertMode:
    return ConvertMode(Settings())


def result(mode: ConvertMode, line: str) -> str | None:
    output = mode.evaluate(line)
    assert output is not None
    return output.copy


@pytest.mark.parametrize(
    ('line', 'expected'),
    [
        # exact definitions
        ('1 in to cm', '2.54'),
        ('1 ft to m', '0.3048'),
        ('1 mi to ft', '5280'),
        ('1 mi to km', '1.609344'),
        ('1 nmi to m', '1852'),
        ('1 lb to kg', '0.45359237'),
        ('1 lb to oz', '16'),
        ('1 st to lb', '14'),
        ('1 ton to lb', '2000'),
        ('1 grain to mg', '64.79891'),
        ('1 gal to L', '3.785411784'),
        ('1 gal to in3', '231'),
        ('1 gal to fl oz', '128'),
        ('1 cup to tbsp', '16'),
        ('1 tbsp to tsp', '3'),
        ('1 imp gal to L', '4.54609'),
        ('1 imp pt to imp fl oz', '20'),
        ('1 L to cm3', '1000'),
        ('1 m3 to L', '1000'),
        ('1 d to h', '24'),
        ('1 wk to min', '10080'),
        ('1 yr to d', '365.2425'),
        ('1 kn to km/h', '1.852'),
        ('60 mph to km/h', '96.56064'),
        ('1 m/s to km/h', '3.6'),
        # temperatures, as temperatures
        ('212 F to C', '100'),
        ('-40 C to F', '-40'),
        ('0 C to K', '273.15'),
        ('0 K to F', '-459.67'),
        ('491.67 R to C', '0'),
        ('98.6 °F to °C', '37'),
        # rounding happens once, at the end
        ('72 F to C', '22.22222222222222222222222222'),
        ('1 km to mi', '0.6213711922373339696174341844'),
        # number forms
        ('1/2 cup to mL', '118.29411825'),
        ('1,000 ft to m', '304.8'),
        ('1e3 g to kg', '1'),
        ('5. in to cm', '12.7'),
        ('-3 ft to in', '-36'),
        ('5km to m', '5000'),
        # names, plurals, case and degree signs
        ('2 Feet to Inches', '24'),
        ('3 nautical miles to km', '5.556'),
        ('1 KM TO M', '1000'),
        ('1 fl oz to mL', '29.5735295625'),
        ('1 µm to nm', '1000'),
        ('1 mcg to mg', '0.001'),
        ('1 hr -> min', '60'),
    ],
)
def test_conversions(mode: ConvertMode, line: str, expected: str) -> None:
    assert result(mode, line) == expected


def test_output_line(mode: ConvertMode) -> None:
    output = mode.evaluate('5 km to mi')
    assert output is not None
    assert strip_ansi(output.text) == '5 km = 3.106855961186669848087170922 mi'


def test_precision_and_commas_apply() -> None:
    mode = ConvertMode(Settings(precision=5, commas=True))
    assert result(mode, '1 km to mi') == '0.62137'
    assert result(mode, '10 mi to ft') == '52,800'


def test_display_format_does_not_apply() -> None:
    mode = ConvertMode(Settings(display_format='eng'))
    assert result(mode, '5 km to m') == '5000'  # not "5k"


def test_convert_the_last_result_again(mode: ConvertMode) -> None:
    mode.evaluate('65 mph to km/h')
    assert result(mode, 'to m/s') == '29.0576'
    assert result(mode, 'to mph') == '65'


def test_overview(mode: ConvertMode) -> None:
    output = mode.evaluate('1 mi')
    assert output is not None and output.copy is None
    text = strip_ansi(output.text)
    assert text.splitlines()[0] == '1 mi is:'
    assert '1609.344 m' in text and '5280 ft' in text and ' mi\n' not in text + '\n'
    assert result(mode, 'to yd') == '1760'  # "to" works after an overview too


def test_below_absolute_zero(mode: ConvertMode) -> None:
    output = mode.evaluate('-300 C to K')
    assert output is not None and 'below absolute zero' in output.text


@pytest.mark.parametrize(
    ('line', 'message'),
    [
        ('5 ft to kg', "Can't convert length \\(ft\\) to mass \\(kg\\)"),
        ('5 furlongs to m', 'Unknown unit "furlongs"'),
        ('5 metres to fet', 'Unknown unit "fet": did you mean'),
        ('5', 'Expected'),
        ('1 ft to', 'Expected a unit after "to"'),
        ('to ft', 'no previous result'),
        ('1/0 ft to m', 'not a valid number'),
    ],
)
def test_errors(mode: ConvertMode, line: str, message: str) -> None:
    with pytest.raises(CalcError, match=message):
        mode.evaluate(line)


def test_every_unit_round_trips_exactly() -> None:
    value = Fraction(37, 3)
    for unit in UNITS:
        for other in units_in(unit.category):
            assert convert(convert(value, unit, other), other, unit) == value


def test_every_unit_is_findable_by_each_name() -> None:
    for unit in UNITS:
        for name in (unit.symbol, *unit.aliases):
            assert find_unit(name) is unit, name
            if len(case_matches(name)) == 1:  # 2.4 (#42): "KN" could be kN or kn, and "cal" is the small calorie
                assert find_unit(name.upper()) is unit, name
                assert find_unit(name.lower()) is unit, name


def test_short_mixed_case_symbols_must_match_exactly() -> None:
    # SI symbols are case-sensitive: "Mm" would be megametres, so it mustn't quietly read as mm
    assert find_unit('Mm') is None
    assert find_unit('Kg') is None
    assert find_unit('KM') is find_unit('km')  # all one case is fine
    assert find_unit('Feet') is find_unit('ft')  # and so are longer names
    assert find_unit('mL') is find_unit('ml')


def test_case_mismatch_gets_a_specific_hint(mode: ConvertMode) -> None:
    with pytest.raises(CalcError, match=r'case-sensitive.*did you mean "mm"'):
        mode.evaluate('5 mm to Mm')


@pytest.mark.parametrize(
    ('text', 'expected'),
    [('1,234 m to m', '1234'), ('1_000 m to m', '1000'), ('1,234.5 m to m', '1234.5'), ('-3/4 m to m', '-0.75')],
)
def test_number_grouping(mode: ConvertMode, text: str, expected: str) -> None:
    output = mode.evaluate(text)
    assert output is not None and output.copy == expected


@pytest.mark.parametrize('text', ['1,2,3 km to m', '12,34 m to m', '1,0000 m to m'])
def test_bad_number_grouping_is_refused(mode: ConvertMode, text: str) -> None:
    # "1,2,3 km" used to be 123 km
    with pytest.raises(CalcError, match='groups of exactly 3 digits'):
        mode.evaluate(text)


def test_numbers_longer_than_ints_allow(mode: ConvertMode) -> None:
    # used to say "not a valid number": int() refuses strings over 4,300 digits
    output = mode.evaluate('1' + '0' * 5000 + ' mm to m')
    assert output is not None and output.copy == '1E+4997'


def test_every_category_has_common_units() -> None:
    for category in CATEGORIES:
        assert sum(unit.common for unit in units_in(category)) >= 3


def test_units_command(mode: ConvertMode, capsys: pytest.CaptureFixture[str]) -> None:
    command = mode.commands()[0]
    command.handler('temp')
    out = strip_ansi(capsys.readouterr().out)
    assert 'Temperature' in out and 'Length' not in out and 'fahrenheit' in out
    with pytest.raises(CalcError, match='Unknown kind of unit'):
        command.handler('colour')


def test_completion(mode: ConvertMode) -> None:
    def texts(line: str) -> list[str]:
        return [s.text for s in mode.suggestions(line, explicit=False)]

    assert 'km' in texts('5 ')  # any unit after a number
    assert texts('5 k')[:5] == ['km', 'kg', 'km/h', 'kn', 'K']  # then the 2.4 units: km², kJ, ...
    assert 'kg' not in texts('5 km to ')  # only units of the same kind after "to"
    assert 'km' not in texts('5 km to ')  # and not the unit you started with
    assert texts('5 km to m') == ['m', 'mm', 'mi']
    assert texts('5 km ') == ['to']
    assert texts('5') == []  # still typing the number
    mode.evaluate('1 kg to g')
    assert 'lb' in texts('to ')
    assert 'ft' not in texts('to ')


def test_results_are_decimals_rounded_once() -> None:
    mode = ConvertMode(Settings(precision=50))
    value = result(mode, '1 km to mi')
    assert value is not None
    assert Decimal(value) == Decimal(1000) / Decimal('1609.344') or len(value) > 40


def test_absurd_exponents_are_refused_quickly(mode: ConvertMode) -> None:
    with pytest.raises(CalcError, match='too large or too small'):
        mode.evaluate('1e9999999999 m to km')  # used to hang building an exact fraction
    assert result(mode, '1e300 m to km') is not None


def test_kinds_command(mode: ConvertMode, capsys: pytest.CaptureFixture[str]) -> None:
    command = next(c for c in mode.commands() if c.name == 'kinds')
    command.handler('')
    out = strip_ansi(capsys.readouterr().out)
    for category in CATEGORIES:
        assert category in out
    assert 'e.g. m, km' in out


def test_help_colours_the_kinds(mode: ConvertMode) -> None:
    from calc import style

    line = next(line for line in mode.help_lines() if 'Kinds of unit' in line)
    for category in CATEGORIES:
        assert style.name(category) in line


# ----------------------------------------------------------------------------------------------
# Several amounts, several units
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('line', 'expected'),
    [
        ('5 ft 9 in to cm', '175.26'),
        ('5\'9" to in', '69'),
        ('5 hrs 45 min to seconds', '20700'),
        ('2 lb 3 oz to oz', '35'),
        ('1 h 30 min 15 s to min', '90.25'),
        ('-5 ft 9 in to in', '-69'),  # the sign applies to all of it
        ('1 1/2 cups to mL', '354.88235475'),  # a mixed number
        ('5 cm3 2 in3 to mL', '37.774128'),  # digits in unit names don't start a new amount
        ('175.26 cm to ft in', '5 ft 9 in'),
        ('20700 s to h min', '5 h 45 min'),
        ('1.5 h to min h', '1 h 30 min'),  # largest unit first, whatever the order typed
        ('5 in to ft in', '5 in'),  # no "0 ft"
        ('-69 in to ft in', '-5 ft 9 in'),
        ('5 ft 9 in to m cm', '1 m 75.26 cm'),
    ],
)
def test_several_amounts_and_units(mode: ConvertMode, line: str, expected: str) -> None:
    assert result(mode, line) == expected


def test_several_amounts_are_shown_as_typed(mode: ConvertMode) -> None:
    output = mode.evaluate('5\'9" to cm')
    assert output is not None and strip_ansi(output.text) == '5 ft 9 in = 175.26 cm'
    output = mode.evaluate('5 ft 9 in')
    assert output is not None and strip_ansi(output.text).startswith('5 ft 9 in is:\n    1.7526 m')


def test_converting_a_split_result_again(mode: ConvertMode) -> None:
    mode.evaluate('175.26 cm to ft in')
    assert result(mode, 'to cm') == '175.26'
    mode.evaluate('69 in to cm')
    assert result(mode, 'to ft in') == '5 ft 9 in'


@pytest.mark.parametrize(
    ('line', 'message'),
    [
        ('5 ft 3 kg to m', "Can't add different kinds of unit: ft \\(length\\) and kg \\(mass\\)"),
        ('5 C 3 F to K', "Can't add temperatures"),
        ('100 C to F C', "Can't split a result into temperatures"),
        ('5 ft 9 inz to cm', 'Unknown unit "inz"'),
        ('5 ft 9 to cm', 'Expected numbers with units'),
        ('5 m to ft kg', "Can't split a result into different kinds of unit"),
        ('5 m to ft ft', 'only appear once'),
    ],
)
def test_several_amount_errors(mode: ConvertMode, line: str, message: str) -> None:
    with pytest.raises(CalcError, match=message):
        mode.evaluate(line)


def test_completion_after_several_amounts(mode: ConvertMode) -> None:
    assert [s.text for s in mode.suggestions('5 ft 9 i', explicit=False)][:1] == ['in']


# ----------------------------------------------------------------------------------------------
# A unit taken as one it also stands for: "16 oz to mL" is fluid ounces
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('line', 'expected', 'shown'),
    [
        ('16 oz to mL', '473.176473', '16 fl oz = 473.176473 mL'),
        ('1 cup to oz', '8', '1 cup = 8 fl oz'),
        ('8 fl oz to oz', '8', '8 fl oz = 8 fl oz'),
        ('1 cup 2 oz to mL', '295.735295625', '1 cup 2 fl oz = 295.735295625 mL'),
        ('2.5 cup to cup oz', '2 cup 4 fl oz', '2.5 cup = 2 cup 4 fl oz'),
        ('10 lb to N', '44.482216152605', '10 lbf = 44.482216152605 N'),
        ('1 lb 4 oz to lbf', '1.25', '1 lbf 4 ozf = 1.25 lbf'),
        ('1 kg to N', '9.80665', '1 kgf = 9.80665 N'),
        ('10 lbf to kg', '4.5359237', '10 lbf = 4.5359237 kgf'),
    ],
)
def test_stand_in_units(mode: ConvertMode, line: str, expected: str, shown: str) -> None:
    output = mode.evaluate(line)
    assert output is not None
    assert output.copy == expected
    text = strip_ansi(output.text)
    assert text.split('\n')[0] == shown
    assert 'is taken as' in text  # the guess is always shown


def test_stand_in_note_names_the_unit(mode: ConvertMode) -> None:
    output = mode.evaluate('16 oz to mL')
    assert output is not None
    assert strip_ansi(output.text).endswith('(oz is taken as fl oz, the US fluid ounce)')


@pytest.mark.parametrize('line', ['16 oz to lb', '1 lb to oz', '1 kg to lb', '2 lbf to N', '1 cup to mL'])
def test_no_note_without_a_stand_in(mode: ConvertMode, line: str) -> None:
    output = mode.evaluate(line)
    assert output is not None
    assert 'taken as' not in output.text


def test_stand_in_in_an_overview(mode: ConvertMode) -> None:
    output = mode.evaluate('1 cup 2 oz')
    assert output is not None
    text = strip_ansi(output.text)
    assert text.startswith('1 cup 2 fl oz is:')
    assert '295.735295625 mL' in text
    assert '(oz is taken as fl oz, the US fluid ounce)' in text


def test_stand_in_when_converting_the_last_result_again(mode: ConvertMode) -> None:
    mode.evaluate('16 oz')  # an overview in masses
    assert result(mode, 'to mL') == '473.176473'


@pytest.mark.parametrize(
    ('line', 'message'),
    [
        ('16 fl oz to g', "Can't convert volume (fl oz) to mass (g)"),  # never the other way round
        ('5 oz to m', "Can't convert mass (oz) to length (m)"),
        ('1 lb to mL', "Can't convert mass (lb) to volume (mL)"),  # only oz is also a volume
        ('1 cup 2 lb to mL', "Can't add different kinds of unit"),
        ('1 oz to mL N', "Can't split a result into different kinds of unit"),
    ],
)
def test_no_stand_in_without_one_way_to_read_it(mode: ConvertMode, line: str, message: str) -> None:
    with pytest.raises(CalcError, match=message.replace('(', r'\(').replace(')', r'\)')):
        mode.evaluate(line)


def _units(*names: str) -> list[Unit]:
    found = [find_unit(name) for name in names]
    assert all(unit is not None for unit in found)
    return [unit for unit in found if unit is not None]


def test_settle_kinds() -> None:
    oz, floz, ozf, lb, lbf, ml, g, n = _units('oz', 'fl oz', 'ozf', 'lb', 'lbf', 'mL', 'g', 'N')
    assert settle_kinds([oz, ml]) == {oz: floz}
    assert settle_kinds([lb, oz, n]) == {lb: lbf, oz: ozf}
    assert settle_kinds([oz, lb, g]) == {}  # already one kind
    assert settle_kinds([floz, g]) is None
    assert settle_kinds([oz, ml, n]) is None


def test_completion_offers_what_a_stand_in_converts_to(mode: ConvertMode) -> None:
    offered = [s.text for s in mode.suggestions('16 oz to m', explicit=False)]
    assert 'mg' in offered  # its own kind first
    assert 'mL' in offered
    assert offered.index('mg') < offered.index('mL')
    assert 'mL' not in [s.text for s in mode.suggestions('1 lb to m', explicit=False)]


def test_as_fraction_on_its_own_after_a_stand_in(mode: ConvertMode) -> None:
    mode.evaluate('16 oz to mL')
    output = mode.redisplay(Request('fraction', 4))
    assert output is not None
    text = strip_ansi(output.text)
    assert text.split('\n')[0] == '16 fl oz = ≈473 1/4 mL'
    assert 'is taken as fl oz' in text
