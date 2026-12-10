"""Regression tests for what the 2.4 code audit found (2.4.1), one test or group per finding."""

import datetime as dt
import time
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import pytest
from helpers import FakeClipboard, ScriptedReader, run, value_of

from calc.app import App
from calc.display import Request, show_number
from calc.errors import CalcError
from calc.modes.calc import CalcMode
from calc.modes.calc.engine import Evaluator
from calc.modes.calc.saves import SaveStore, decode, encode
from calc.modes.time import TimeMode
from calc.numbers import int_text, parse_number, whole_number
from calc.settings import Settings

NOW = dt.datetime(2026, 11, 27, 12, 25, 0)


def lines(out: str) -> list[str]:
    return [line for line in out.splitlines() if line]


@pytest.fixture
def timed(app: App) -> App:
    mode = app.modes['time']
    assert isinstance(mode, TimeMode)
    mode.engine.now = lambda: NOW
    return app


# ----------------------------------------------------------------------------------------------
# Calc mode
# ----------------------------------------------------------------------------------------------

PI_50 = '3.1415926535897932384626433832795028841971693993751'


def test_undo_never_brings_back_a_less_precise_pi(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    # undo used to restore the 16-digit pi from before "prec 50", and it then stayed at 16 digits
    run(app, capsys, 'x = 1', 'prec 50', 'pi', 'prec 28', 'pi', 'undo', 'undo', 'undo', 'prec 50')
    assert lines(run(app, capsys, 'pi')) == [PI_50]
    assert app.preview('pi') == f'= {PI_50}'
    run(app, capsys, 'undo')  # back before the last "pi", with prec still 50
    assert app.preview('pi * 1') == f'= {PI_50}'


def test_undo_keeps_a_pi_of_your_own(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'pi = 3', 'prec 50', 'x = 1', 'undo')
    assert lines(run(app, capsys, 'pi')) == ['3']


@pytest.mark.parametrize(
    'line', ['bits(1e9999999999)', 'field(1e9999999999, 0, 3)', 'bswap16(-1e999999)', 'signed(1e999999999, 8)']
)
def test_bit_helpers_refuse_huge_numbers_quickly(engine: Evaluator, line: str) -> None:
    # bits(1e9999999999) used to try to build a ten-billion-digit int, and never finished
    start = time.perf_counter()
    with pytest.raises(CalcError, match='limited to numbers of up to 100,000 digits'):
        engine.evaluate(line)
    assert time.perf_counter() - start < 1


def test_bit_helper_errors_with_long_numbers(engine: Evaluator) -> None:
    with pytest.raises(CalcError, match="which a 5,001-digit number isn't"):
        engine.evaluate('bswap16(10**5000)')


def test_huge_ints_save_and_load(app: App, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    # saving an int over 4,300 digits used to fail with Python's "Exceeds the limit" ValueError
    mode = app.modes['calc']
    assert isinstance(mode, CalcMode)
    mode.saves = SaveStore(tmp_path)
    run(app, capsys, 'decimal off', 'x = 10**5000 + 1', 'save big', 'reset', 'load big')
    assert mode.engine.namespace['x'] == 10**5000 + 1
    assert decode(encode(-(10**6000))) == -(10**6000)


@pytest.mark.parametrize('text', ['1.5', '1e3', '12a', '', '9' * 100_002])
def test_saved_ints_must_be_digits(text: str) -> None:
    with pytest.raises(ValueError):
        decode({'type': 'int', 'value': text})


@pytest.mark.parametrize('name', ['con', 'NUL', 'Com1', 'lpt9', 'aux'])
def test_windows_device_names_cant_be_saved_sets(tmp_path: Path, name: str) -> None:
    with pytest.raises(CalcError, match='Windows keeps it for a device'):
        SaveStore(tmp_path).path(name)
    SaveStore(tmp_path).path('console')  # only the exact names


@pytest.mark.parametrize(
    'line',
    [
        'import fractions as fraction',
        'from builtins import sum',
        'from fractions import Fraction as mod',
        'import math as __dec__',
    ],
)
def test_imports_cant_bind_reserved_names(engine: Evaluator, line: str) -> None:
    # "import fractions as fraction" used to bind it, and "5 in fraction" then silently showed 5
    with pytest.raises(CalcError):
        engine.evaluate(line)


def test_imports_can_still_bind_command_words(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert 'Imported time' in run(app, capsys, 'import time')
    assert lines(run(app, capsys, 'time.time() > 0')) == ['True']


def test_reset_forgets_what_would_carry_to_convert(app: App) -> None:
    reader = ScriptedReader('5', 'reset', 'convert', 'exit')
    app.run(reader)
    assert reader.defaults[-1] == ''


def test_copy_raw_tidies_at_the_precision_setting(
    app: App, capsys: pytest.CaptureFixture[str], clipboard: FakeClipboard
) -> None:
    run(app, capsys, 'prec 50', '1e40', 'copy raw')
    assert clipboard.copies[-1] == '1' + '0' * 40  # as shown, not "1E+40"


@pytest.mark.parametrize(('line', 'hint'), [('undo 5', '"undo" takes nothing after it'), ('reset all', '"reset"')])
def test_a_command_given_an_argument_it_doesnt_take(
    app: App, capsys: pytest.CaptureFixture[str], line: str, hint: str
) -> None:
    out = run(app, capsys, line)
    assert 'SyntaxError' in out and hint in out


def test_comb_and_perm_of_huge_numbers_are_refused_before_the_work() -> None:
    engine = Evaluator(Settings(clipboard=False))
    start = time.perf_counter()
    for line in ('comb(10**99999, 50)', 'perm(10**99999, 50)'):
        with pytest.raises(CalcError, match='more than 100,000 digits'):
            engine.evaluate(line)
    assert time.perf_counter() - start < 2
    assert value_of(engine, 'comb(10**400, 2)') == Decimal(10**400 * (10**400 - 1) // 2)


# ----------------------------------------------------------------------------------------------
# Display
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('value', 'places', 'expected'),
    [
        (Decimal('0.000001'), 2, '0.00'),
        (Decimal('0.0000001'), 2, '0.00'),  # used to be "1.00E-7", while 0.000001 was "0.00"
        (Decimal('-1E-30'), 2, '0.00'),
        (Decimal('5E-7'), 6, '0.000001'),
        (Decimal('1.234E-9'), 12, '0.000000001234'),
        (1e-7, 3, '0.000'),
        (Decimal('1.267650600228229401496703205E+30'), 2, '1.27E+30'),  # too long to write out: kept
    ],
)
def test_places_writes_small_numbers_out(value: Decimal | float, places: int, expected: str) -> None:
    assert show_number(value, Settings(places=places, places_fixed=True)).text == expected


def test_as_fraction_says_how_far_off_without_floats() -> None:
    # the difference used to go through a float: "off by 0" when it was below 1E-308
    shown = show_number(
        Fraction(10**400 * 3 + 1, 3 * 10**400) + Fraction(1, 10**500), Settings(), request=Request('fraction')
    )
    assert shown.note == 'off by 3.3E-401'
    assert show_number(Decimal('3.141592653589793238462643383'), Settings(), request=Request('fraction')).note == (
        'off by 2.7E-7'
    )


def test_fractions_of_huge_numbers_show() -> None:
    # str() of an int over 4,300 digits raised ValueError
    big = Decimal(10**5000)
    assert show_number(big, Settings(), request=Request('fraction')).text == int_text(10**5000)
    assert show_number(Fraction(10**5000 + 1, 2), Settings(), request=Request('fraction'), mixed=True).text.endswith(
        ' 1/2'
    )


def test_width_note_for_a_huge_number(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    out = run(app, capsys, 'format hex', 'width 32', 'decimal off', '10**5000')
    assert "The number doesn't fit in 32 bits" in out and 'ValueError' not in out
    assert "300 doesn't fit in 8 bits" in run(app, capsys, 'width 8', '300')


# ----------------------------------------------------------------------------------------------
# The live preview
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    'line',
    ["'a' * 10**9", '[0] * 10**9', '10**9 * [0]', '[[0] * 5000] * 5000', "'ab' * 10**6", 'decimal'],
)
def test_the_preview_doesnt_build_huge_things(app: App, line: str) -> None:
    start = time.perf_counter()
    assert app.preview(line) is None or line == 'decimal'
    assert time.perf_counter() - start < 0.5


def test_the_preview_still_shows_small_repetitions(app: App) -> None:
    assert app.preview("'ab' * 3") == '= ababab'
    assert app.preview('[0] * 3') == '= [0, 0, 0]'


def test_a_long_preview_is_cut_to_one_line(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'prec 5000')
    shown = app.preview('1/3')
    assert shown is not None and len(shown) == 200 and shown.endswith('…')


def test_a_fuse_type_on_its_own_isnt_previewed(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'fuses')
    assert app.preview('mini') is None  # it would say "Fuse type is now mini"
    assert 'roughly' in (app.preview('mini 10 5') or '')


# ----------------------------------------------------------------------------------------------
# The app
# ----------------------------------------------------------------------------------------------


def test_enter_cancels_are_you_sure(app: App, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    mode = app.modes['calc']
    assert isinstance(mode, CalcMode)
    mode.saves = SaveStore(tmp_path)
    run(app, capsys, 'x = 1', 'save a')
    assert '(anything else cancels)' in run(app, capsys, 'saves clear')
    assert lines(run(app, capsys, '')) == ['(Cancelled)']  # used to leave the question open
    run(app, capsys, 'y')
    assert list(tmp_path.glob('*.json')) == [tmp_path / 'a.json']


def test_showing_a_result_again_isnt_an_undo_step(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    for mode, line in (('calc', '5'), ('time', '1:30'), ('convert', '5 ft to in'), ('fuses', 'mini 10 5')):
        run(app, capsys, mode, line)
        steps = len(app.undo_steps[mode])
        run(app, capsys, 'as fraction')
        assert len(app.undo_steps[mode]) == steps, mode


def test_repeating_a_line_is_a_step_in_every_mode(timed: App, capsys: pytest.CaptureFixture[str]) -> None:
    # as in calc mode; time and fuses mode used to compare by value, and skipped the repeat
    for mode, line in (('time', '1:30 + 1:00'), ('fuses', 'mini 10 5'), ('convert', '1 ft to in')):
        run(timed, capsys, mode, line, line)
        assert lines(run(timed, capsys, 'undo'))[0].startswith(f'Undid "{line}" (1 more step')


# ----------------------------------------------------------------------------------------------
# Time mode
# ----------------------------------------------------------------------------------------------


def test_info_and_age_say_what_they_assumed(timed: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(timed, capsys, 'time')
    assert '(5/16 read as 5/16/2026)' in run(timed, capsys, 'info 5/16')
    out = run(timed, capsys, 'age 3/4/90')
    assert '(90 read as 1990)' in out
    assert 'read as' not in run(timed, capsys, 'info 5/16/2026')


@pytest.mark.parametrize(
    ('line', 'expected'), [('7:30:30 in h:mm', '≈7:31'), ('7:30:29 in h:mm', '≈7:30'), ('-7:30:30 in h:mm', '≈-7:31')]
)
def test_h_mm_rounds_half_a_minute_up(
    timed: App, capsys: pytest.CaptureFixture[str], line: str, expected: str
) -> None:
    run(timed, capsys, 'time')
    assert lines(run(timed, capsys, line))[0] == expected


@pytest.mark.parametrize('line', ['now - 5pm', '5pm - now'])
def test_clock_and_moment_hint_at_since_and_until(timed: App, capsys: pytest.CaptureFixture[str], line: str) -> None:
    run(timed, capsys, 'time')
    assert 'use "until 5pm" or "since 5pm"' in run(timed, capsys, line)


# ----------------------------------------------------------------------------------------------
# Shared number reading
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('text', 'expected'),
    [('1.5/2', Fraction(3, 4)), ('1e3/4', Fraction(250)), ('1 1/2', Fraction(3, 2)), ('-3/4', Fraction(-3, 4))],
)
def test_parse_number(text: str, expected: Fraction) -> None:
    assert parse_number(text) == expected  # "1.5/2" used to be read as 1/2


@pytest.mark.parametrize('text', ['1/2/3', 'inf', '1/0', 'nan'])
def test_parse_number_rejects(text: str) -> None:
    with pytest.raises(CalcError):
        parse_number(text)


@pytest.mark.parametrize(
    ('value', 'expected'),
    [
        (Decimal('5'), 5),
        (Decimal('5.0'), 5),
        (Decimal('5.5'), None),
        (Decimal('1E+99999'), 10**99999),
        (Decimal('1E+100000'), None),
        (Decimal('NaN'), None),
        (Fraction(6, 3), 2),
        (Fraction(1, 3), None),
        (2.0, 2),
        (float('inf'), None),
        (True, 1),
        ('5', None),
    ],
    ids=lambda value: 'huge' if isinstance(value, int) and value.bit_length() > 1000 else repr(value),
)
def test_whole_number(value: object, expected: int | None) -> None:
    assert whole_number(value) == expected


def test_int_text_has_no_length_limit() -> None:
    assert int_text(-(10**5000)) == '-1' + '0' * 5000
    assert int_text(12) == '12'


def test_clear_is_any_case(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'x = 1')
    assert lines(run(app, capsys, 'vars Clear')) == ['Removed 1 variable (ans and prev are kept)']
    assert 'There are no saved variables to delete' in run(app, capsys, 'saves CLEAR')
