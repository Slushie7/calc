"""Display options shared by every mode (#6/#17 places, #12/#45 as fraction, as hex/bin/dec, #20 width)."""

from decimal import Decimal
from fractions import Fraction

import pytest
from helpers import FakeClipboard, run

from calc.app import App
from calc.display import Request, show_number, split_request
from calc.errors import CalcError
from calc.settings import Settings


def last(out: str) -> str:
    """The last line printed."""
    return out.rstrip('\n').splitlines()[-1]


def first(out: str) -> str:
    return out.strip('\n').splitlines()[0]


# ----------------------------------------------------------------------------------------------
# Reading a display request
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('text', 'rest', 'request_'),
    [
        ('pi as fraction', 'pi', Request('fraction')),
        ('pi in fraction', 'pi', Request('fraction')),
        ('pi AS Fractions 16', 'pi', Request('fraction', 16)),
        ('255 as hex', '255', Request('hex')),
        ('255 in hex 8', '255', Request('hex', 8)),
        ('5 as bin', '5', Request('bin')),
        ('5 as binary 16', '5', Request('bin', 16)),
        ('10 as dec', '10', Request('dec')),
        ('10 in decimal', '10', Request('dec')),
        ('as fraction', '', Request('fraction')),
        ('  in hex 4  ', '', Request('hex', 4)),
        ('175 cm to ft in as fraction 16', '175 cm to ft in', Request('fraction', 16)),
        ('2/3 as fraction 16 reduce', '2/3', Request('fraction', 16, reduce=True)),
        ('2/3 in fraction 16 REDUCED', '2/3', Request('fraction', 16, reduce=True)),
        ('as fraction reduce', '', Request('fraction', reduce=True)),
        # "/" is short for "fraction"
        ('2/3 as /', '2/3', Request('fraction')),
        ('2/3 in / 16', '2/3', Request('fraction', 16)),
        ('2/3 as /16', '2/3', Request('fraction', 16)),
        ('2/3 as / 16 reduce', '2/3', Request('fraction', 16, reduce=True)),
        ('as /8', '', Request('fraction', 8)),
        ('5/16/26 as /', '5/16/26', Request('fraction')),
    ],
)
def test_split_request(text: str, rest: str, request_: Request) -> None:
    assert split_request(text) == (rest, request_)


@pytest.mark.parametrize(
    'text',
    [
        '5 in hexagon',
        'x in fractions_list',
        'as',
        'hex',
        '5 as hex x',
        "'as hex'",
        'ashex',
        '5 as/16',  # "/" needs a space before it, as the words do
        '1 as fraction16',
        '3 reduce',
        '1 as /x',
    ],
)
def test_lines_without_a_request_are_left_alone(text: str) -> None:
    assert split_request(text) == (text, None)


def test_bad_requests() -> None:
    with pytest.raises(CalcError, match='at least 1'):
        split_request('3 as fraction 0')
    with pytest.raises(CalcError):
        split_request('3 as dec 4')
    with pytest.raises(CalcError, match='at least 1'):
        split_request('3 as / 0')
    with pytest.raises(CalcError, match='only goes with "as fraction"'):
        split_request('255 as hex 8 reduce')


def test_request_names() -> None:
    assert str(Request('fraction', 16)) == 'as fraction 16'
    assert str(Request('fraction', 16, reduce=True)) == 'as fraction 16 reduced'
    assert str(Request('hex')) == 'as hex'


# ----------------------------------------------------------------------------------------------
# places N
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('value', 'places', 'trimmed', 'fixed'),
    [
        (Decimal(3), 2, '3', '3.00'),
        (Decimal('2.5'), 2, '2.5', '2.50'),
        (Decimal('2.675'), 2, '2.68', '2.68'),  # half-up, unlike round()'s ties-to-even
        (Decimal('2.665'), 2, '2.67', '2.67'),
        (Decimal('2.6951'), 2, '2.7', '2.70'),  # rounded first, then the zero trimmed
        (Decimal('-2.675'), 2, '-2.68', '-2.68'),
        (Decimal('-0.001'), 2, '0', '0.00'),  # no "-0" or "-0.00"
        (Decimal('100'), 2, '100', '100.00'),  # (only zeros after the point are trimmed)
        (Decimal('0.5'), 0, '1', '1'),
        (Decimal('1.5'), 0, '2', '2'),
        (Decimal('2.5'), 0, '3', '3'),
        (Fraction(1, 3), 4, '0.3333', '0.3333'),
        (Decimal('1.23456E+40'), 2, '1.23E+40', '1.23E+40'),  # exponent form keeps its exponent
        (Decimal('1.2E+40'), 3, '1.2E+40', '1.200E+40'),
        (Decimal('9.999E+40'), 2, '1E+41', '1.00E+41'),
    ],
)
def test_places(value: Decimal | Fraction, places: int, trimmed: str, fixed: str) -> None:
    assert show_number(value, Settings(places=places)).text == trimmed
    assert show_number(value, Settings(places=places, places_fixed=True)).text == fixed


def test_places_in_calc_mode(app: App, capsys: pytest.CaptureFixture[str], clipboard: FakeClipboard) -> None:
    run(app, capsys, 'places 2')
    assert last(run(app, capsys, '2.675')) == '2.68'
    assert clipboard.copies[-1] == '2.68'  # the clipboard gets what's shown
    assert last(run(app, capsys, '1/3')) == '0.33'
    assert last(run(app, capsys, '[1, 2.5]')) == '[1, 2.5]'
    assert last(run(app, capsys, '1')) == '1'
    # the value underneath keeps full precision
    assert last(run(app, capsys, '1/3 * 3')) == '1'
    run(app, capsys, 'x = 1/3')
    assert last(run(app, capsys, 'x * 300')) == '100'
    assert app.mode.last_output is not None
    assert app.mode.last_output.raw == '99.99999999999999999999999999'
    run(app, capsys, 'places 2 fixed')
    assert last(run(app, capsys, '[1, 2.5]')) == '[1.00, 2.50]'
    assert last(run(app, capsys, 'ans[0] if False else 3')) == '3.00'
    assert clipboard.copies[-1] == '3.00'
    run(app, capsys, 'places off')
    assert last(run(app, capsys, '2.675')) == '2.675'


def test_places_setting(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert 'Decimal places is now at most 3 decimals' in run(app, capsys, 'places 3')
    assert (app.settings.places, app.settings.places_fixed) == (3, False)
    for line in ('places 2 fixed', 'places fixed 2', 'places FIXED 2', 'places  2   fixed'):
        assert 'Decimal places is now exactly 2 decimals (padded with zeros)' in run(app, capsys, line)
        assert (app.settings.places, app.settings.places_fixed) == (2, True)
    assert 'Decimal places is now at most 2 decimals' in run(app, capsys, 'places 2')  # "fixed" is off again
    assert not app.settings.places_fixed
    assert 'Decimal places is now off' in run(app, capsys, 'places off')
    assert app.settings.places is None
    for bad in ('-1', '101', 'many', 'fixed', 'off fixed', '2 fixed fixed', '2 3', '2 exact'):
        assert 'Error' in run(app, capsys, f'places {bad}'), bad


def test_places_in_convert_mode(app: App, capsys: pytest.CaptureFixture[str], clipboard: FakeClipboard) -> None:
    run(app, capsys, 'convert', 'places 3')
    assert last(run(app, capsys, '1 mile to km')) == '1 mi = 1.609 km'
    assert clipboard.copies[-1] == '1.609'
    run(app, capsys, 'places 3 fixed')
    assert last(run(app, capsys, '1 mile to km')) == '1.000 mi = 1.609 km'


def test_places_in_time_mode(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'time', 'places 2')
    assert first(run(app, capsys, '7:30 + 4:51')) == '12:21 (12.35 hours)'
    assert first(run(app, capsys, '7:30 + 0:51 in hours')) == '8.35 hours'
    assert first(run(app, capsys, '8:00 / 0:20')) == '24'
    assert first(run(app, capsys, '0:20 + 0:13')) == '0:33 (33 minutes)'
    assert first(run(app, capsys, '7:30')) == '7:30 (7.5 hours)'  # h:mm itself isn't affected
    run(app, capsys, 'places 2 fixed')
    assert first(run(app, capsys, '8:00 / 0:20')) == '24.00'
    assert first(run(app, capsys, '7:30')) == '7:30 (7.50 hours)'


def test_places_in_fuses_mode(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'fuses')
    assert '5.8 A' in run(app, capsys, 'standard 10 50')
    run(app, capsys, 'places 2')
    assert '5.84 A' in run(app, capsys, 'standard 10 50')


# ----------------------------------------------------------------------------------------------
# as fraction [N]
# ----------------------------------------------------------------------------------------------


def test_fractions_in_calc_mode(app: App, capsys: pytest.CaptureFixture[str], clipboard: FakeClipboard) -> None:
    assert run(app, capsys, '0.75 as fraction').split('\n')[0] == '3/4'
    assert run(app, capsys, '2.5 in fraction').split('\n')[0] == '5/2'  # improper: it pastes back as Python
    out = run(app, capsys, 'pi as fraction')
    assert out.strip().splitlines() == ['≈355/113', '(off by 2.7E-7)']
    assert clipboard.copies[-1] == '355/113'
    assert first(run(app, capsys, '2/3 as fraction 16')) == '≈11/16'
    assert first(run(app, capsys, '0.5 as fraction 16')) == '8/16'  # a denominator given is kept
    assert first(run(app, capsys, '0.5 as fraction 16 reduce')) == '1/2'
    assert first(run(app, capsys, '0.5 as fraction 16 reduced')) == '1/2'
    assert first(run(app, capsys, '2/3 as fraction 16 reduce')) == '≈11/16'  # not reducible: stays over 16
    assert first(run(app, capsys, '2 as fraction 16')) == '32/16'
    assert first(run(app, capsys, '0.75 as fraction')) == '3/4'  # without a denominator, always reduced
    assert first(run(app, capsys, '1e6 as fraction')) == '1000000'


def test_fraction_on_its_own_uses_the_last_result(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, '1.375')
    assert first(run(app, capsys, 'as fraction')) == '11/8'
    assert first(run(app, capsys, 'as fraction 4')) == '≈6/4'
    assert first(run(app, capsys, 'as fraction 4 reduce')) == '≈3/2'
    assert first(run(app, capsys, 'as / 4')) == '≈6/4'
    assert app.mode.engine.ans == Decimal('1.375')  # type: ignore[attr-defined]  # unchanged


def test_nothing_to_redisplay(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    for mode in ('calc', 'convert', 'time', 'fuses'):
        run(app, capsys, mode)
        assert 'Error: There is no result to show as fraction' in run(app, capsys, 'as fraction')


def test_fraction_is_reserved_in_calc_mode(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert 'cannot be used as a variable name' in run(app, capsys, 'fraction = 3')
    assert last(run(app, capsys, '2 in [1, 2]')) == 'True'  # Python's "in" still works


def test_fractions_in_convert_mode(app: App, capsys: pytest.CaptureFixture[str], clipboard: FakeClipboard) -> None:
    run(app, capsys, 'convert')
    assert first(run(app, capsys, '175 cm to ft in as fraction 16')) == '175 cm = ≈5 ft 8 14/16 in'
    assert first(run(app, capsys, '175 cm to ft in as fraction 16 reduce')) == '175 cm = ≈5 ft 8 7/8 in'
    assert first(run(app, capsys, '175 cm to ft in as /16')) == '175 cm = ≈5 ft 8 14/16 in'
    assert clipboard.copies[-1] == '5 ft 8 14/16 in'
    assert first(run(app, capsys, '182.88 cm to ft in as fraction 16')) == '182.88 cm = 6 ft 0 in'  # carries
    assert (
        first(run(app, capsys, '1.5 ft to in as fraction')) == '1.5 ft = 18 in'
    )  # the amount typed is shown as typed
    assert first(run(app, capsys, '3 in to ft as fraction')) == '3 in = 1/4 ft'
    run(app, capsys, '10 in to cm')
    assert first(run(app, capsys, 'as fraction 2')) == '10 in = ≈25 1/2 cm'  # mixed numbers in convert mode


def test_fractions_in_time_mode(app: App, capsys: pytest.CaptureFixture[str], clipboard: FakeClipboard) -> None:
    run(app, capsys, 'time')
    assert first(run(app, capsys, '7:30 as fraction')) == '7 1/2 hours'
    assert first(run(app, capsys, '7:20 as fraction 4')) == '≈7 1/4 hours'
    assert clipboard.copies[-1] == '7 1/4'
    assert first(run(app, capsys, '90 minutes in hours as fraction')) == '1 1/2 hours'
    assert 'Only numbers and durations can be shown as fraction' in run(app, capsys, '9:30am as fraction')
    assert "Months vary in length, so 5 months can't be shown as fraction" in run(app, capsys, '5 months as fraction')


def test_fractions_in_fuses_mode(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'fuses', 'standard 10 50')
    out = run(app, capsys, 'as fraction 8')
    assert 'roughly 5 7/8 A' in out
    assert '≈' not in out  # "roughly" says it already


# ----------------------------------------------------------------------------------------------
# as hex / bin / dec [N]
# ----------------------------------------------------------------------------------------------


def test_hex_and_binary(app: App, capsys: pytest.CaptureFixture[str], clipboard: FakeClipboard) -> None:
    assert last(run(app, capsys, '255 as hex')) == '0xFF'
    assert clipboard.copies[-1] == '0xFF'
    assert last(run(app, capsys, '255 in hex 4')) == '0x00FF'
    assert last(run(app, capsys, '5 as bin')) == '0b101'
    assert last(run(app, capsys, '5 as binary 8')) == '0b00000101'
    assert last(run(app, capsys, '-10 as hex')) == '-0xA'
    assert last(run(app, capsys, 'as bin')) == '-0b1010'  # on its own: the last result
    assert last(run(app, capsys, '[10, 11] as hex')) == '[0xA, 0xB]'
    assert app.settings.display_format == 'default'  # the format setting is untouched


def test_hex_needs_a_whole_number(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert "Error: Only whole numbers can be shown as hex, and 1.5 isn't one" in run(app, capsys, '1.5 as hex')
    assert 'Error: Only numbers can be shown as hex, not text' in run(app, capsys, "'abc' as hex")
    run(app, capsys, 'convert')
    assert "and 3.048 isn't one" in run(app, capsys, '10 ft to m as hex')
    run(app, capsys, 'time')
    assert 'Only numbers can be shown as hex, not a duration' in run(app, capsys, '7:30 as hex')
    assert last(run(app, capsys, '8:00 / 0:20 as hex')) == '0x18'


def test_as_dec_while_format_hex_is_on(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'format hex')
    assert last(run(app, capsys, '255')) == '0xFF'
    assert last(run(app, capsys, 'as dec')) == '255'
    assert last(run(app, capsys, '256 in decimal')) == '256'


# ----------------------------------------------------------------------------------------------
# width 8|16|32|64|off
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('width', 'hex_', 'bin_'),
    [
        (8, '0xF6', '0b11110110'),
        (16, '0xFFF6', '0b1111111111110110'),
        (32, '0xFFFFFFF6', '0b' + '1' * 28 + '0110'),
        (64, '0x' + 'F' * 15 + '6', '0b' + '1' * 60 + '0110'),
    ],
)
def test_width_shows_twos_complement(
    app: App, capsys: pytest.CaptureFixture[str], width: int, hex_: str, bin_: str
) -> None:
    assert f'Register width is now {width} bits' in run(app, capsys, f'width {width}')
    assert last(run(app, capsys, '-10 as hex')) == hex_
    assert last(run(app, capsys, '-10 as bin')) == bin_


def test_width_pads_and_notes(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'width 32')
    assert last(run(app, capsys, '10 as hex')) == '0x0000000A'  # padded to the full width
    assert last(run(app, capsys, '10 as hex 2')) == '0x0A'  # unless a padding is given
    out = run(app, capsys, '2**40 as hex')
    assert out.strip().splitlines() == [
        '0x10000000000',
        "(1099511627776 doesn't fit in 32 bits, so it's shown as a plain number)",
    ]
    assert last(run(app, capsys, '2**32 - 1 as hex')) == '0xFFFFFFFF'  # unsigned fits too
    assert "doesn't fit" in run(app, capsys, '-(2**31) - 1 as hex')
    assert last(run(app, capsys, '-(2**31) as hex')) == '0x80000000'
    run(app, capsys, 'format hex')
    assert last(run(app, capsys, '-1')) == '0xFFFFFFFF'  # the format setting uses it too
    assert last(run(app, capsys, '-1 as dec')) == '-1'
    assert last(run(app, capsys, '1.5')) == '1.5'
    run(app, capsys, 'width off')
    assert last(run(app, capsys, '-1')) == '-0x1'


def test_width_setting(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert app.settings.width is None
    run(app, capsys, 'width 16')
    assert app.settings.width == 16
    assert 'Error' in run(app, capsys, 'width 12')
    assert app.settings.width == 16
    assert 'Register width is now off' in run(app, capsys, 'width off')
    assert app.settings.width is None


# ----------------------------------------------------------------------------------------------
# copy and copy raw keep the difference between shown and stored
# ----------------------------------------------------------------------------------------------


def test_raw_value_is_full_precision(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'places 2', '2/3')
    output = app.mode.last_output
    assert output is not None
    assert output.copy == '0.67'
    assert output.raw == '0.6666666666666666666666666667'
    run(app, capsys, 'time', '7:30 + 0:51 in hours')
    output = app.mode.last_output
    assert output is not None
    assert (output.copy, output.raw) == ('8.35', '8.35')
