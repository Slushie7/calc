"""One test per finding of "calc v2.5 — Code Audit & Usability Review" (bugs B1-B21, usability U1-U8).

Each test's docstring names the finding. B4's hang turned out not to happen (see its test), but the
code path it points at was still wrong, so the test checks the corrected behaviour too.
"""

import datetime as dt
import sys
import threading
import time
from decimal import Decimal
from fractions import Fraction

import pytest
from helpers import FakeClipboard, ScriptedReader, run

from calc import lexing
from calc.app import App
from calc.display import engineering
from calc.errors import CalcError
from calc.modes.fuses.mode import format_current
from calc.modes.time import TimeMode
from calc.modes.time.values import _days_in_month, clock_text, hms
from calc.numbers import parse_number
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


def in_mode(app: App, name: str) -> App:
    app.mode = app.modes[name]
    return app


def seconds(start: float) -> float:
    return time.perf_counter() - start


# ----------------------------------------------------------------------------------------------
# Crashes and hang vectors
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize('line', ['1 deg 1 rad 1 turn', '1 N 1 lbf 1 kgf'])
def test_b1_overview_with_every_common_unit_typed(app: App, capsys: pytest.CaptureFixture[str], line: str) -> None:
    """B1: convert's overview raised IndexError when the input used every common unit of its kind."""
    out = run(in_mode(app, 'convert'), capsys, line)
    assert 'Error' not in out and 'IndexError' not in out
    assert len(lines(out)) == 4  # "... is:" and the total in each of the three units
    assert 'convert it to one' in run(app, capsys, 'copy')


def test_b2_december_9999(timed: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B2: _days_in_month(9999, 12) built the date 10000-01-01 and raised ValueError."""
    assert _days_in_month(9999, 12) == 31
    run(timed, capsys, 'time')
    assert lines(run(timed, capsys, '11/30/9999 + 1 month')) == ['12/30/9999 (Thursday)']
    assert lines(run(timed, capsys, '12/31/9999 - 1/1/2026'))[0].startswith('2912442 days (')


def test_b3_round_carrying_into_a_new_digit(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B3: round() raised InvalidOperation when rounding carried a new digit at the precision limit."""
    assert lines(run(app, capsys, 'round(9999999999999999999999999999.9, 0)')) == ['10000000000000000000000000000']
    assert lines(run(app, capsys, 'round(1.23, -10**9)', 'round(-9.99, 1)')) == ['0', '-10']
    assert lines(run(app, capsys, 'prec 2', 'round(9.99, 1)'))[-1] == '10'


@pytest.mark.parametrize('line', ['factorial(10**309)', 'perm(10**309)', 'comb(10**400, 10**309)'])
def test_b4_factorial_of_a_number_too_big_for_a_float(app: App, capsys: pytest.CaptureFixture[str], line: str) -> None:
    """B4: an OverflowError from lgamma was taken to mean "not too big".

    The hang the review predicted didn't happen: math.factorial, comb and perm refuse arguments over
    sys.maxsize themselves, at once. But the error was Python's own ("factorial() argument should not
    exceed 9223372036854775807"); now it's calc's size limit, as for any other huge result."""
    start = time.perf_counter()
    assert 'more than 100,000 digits' in run(app, capsys, line)
    assert seconds(start) < 1


def test_b4_trivial_cases_of_huge_arguments(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B4 (part 2): comb(n, 0) and comb(n, n) are 1 however large n is, so they aren't refused."""
    assert lines(run(app, capsys, 'comb(10**309, 0)', 'comb(10**309, 10**309)', 'perm(10**309, 0)')) == ['1'] * 3


@pytest.mark.parametrize('line', ['1E+10000000 as fraction', "Decimal('1E-10000000') + Fraction(1, 2)"])
def test_b5_huge_exponents_as_fractions(app: App, capsys: pytest.CaptureFixture[str], line: str) -> None:
    """B5 (part 1): Fraction(Decimal) on a number with an enormous exponent built a ten-million-digit int."""
    run(app, capsys, 'from fractions import Fraction')
    start = time.perf_counter()
    assert 'too large or too small to work with as an exact fraction' in run(app, capsys, line)
    assert seconds(start) < 1


def test_b5_zero_padding_has_a_limit(app: App, capsys: pytest.CaptureFixture[str], tmp_path: object) -> None:
    """B5 (part 2): "format hex 100000000" was accepted (and saved), and padded every result to 100 MB."""
    assert 'zero-padded to at most 1,024 digits' in run(app, capsys, 'format hex 100000000')
    assert app.settings.pad == 0
    assert 'zero-padded to at most 1,024 digits' in run(app, capsys, '5 as hex 99999999999')
    assert lines(run(app, capsys, '5 as bin 8')) == ['0b00000101']


@pytest.mark.parametrize('line', ['sum(range(10**8))', '[i for i in range(10**8)]', 'list(range(10**9))'])
def test_b5_preview_refuses_huge_ranges(app: App, line: str) -> None:
    """B5 (part 3): the live preview ran range-driven loops of any length on its background thread."""
    start = time.perf_counter()
    assert app.preview(line) is None
    assert seconds(start) < 1
    assert app.preview('sum(range(100))') == '= 4950'


# ----------------------------------------------------------------------------------------------
# Silent wrong results
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('line', 'shown'),
    [
        ('1 month - 5 days', '1 month - 5 days'),
        ('1 year - 3 workdays', '1 year - 3 workdays'),
        ('-1 month + 5 days', '-1 month + 5 days'),
        ('-1 month - 5 days', '-1 month 5 days'),  # all of it negative: one sign in front, as before
        ('1 month 5 days', '1 month 5 days'),
    ],
)
def test_b6_mixed_sign_calendar_durations(
    timed: App, capsys: pytest.CaptureFixture[str], line: str, shown: str
) -> None:
    """B6: a duration whose parts had different signs lost or moved a sign ("1 month - 5 days" showed as
    "1 month 5 days")."""
    run(timed, capsys, 'time')
    assert lines(run(timed, capsys, line))[0] == shown


def test_b7_as_fraction_split_keeps_the_exact_last_result(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B7: "as fraction 16" on a split into units stored the rounded value, so "to cm" after it gave 174.9425."""
    in_mode(app, 'convert')
    assert lines(run(app, capsys, '175 cm to ft in as fraction 16')) == ['175 cm = ≈5 ft 8 14/16 in']
    assert lines(run(app, capsys, 'to cm'))[0].endswith('= 175 cm')


@pytest.mark.parametrize(
    ('value', 'places', 'fixed', 'shown'),
    [
        ('999.999', 2, False, '1k'),
        ('999999', 2, False, '1M'),
        ('999999', 2, True, '1.00M'),
        ('-999.999', 2, False, '-1k'),
    ],
)
def test_b8_engineering_carries_into_the_next_prefix(value: str, places: int, fixed: bool, shown: str) -> None:
    """B8: "format eng" with places showed 999999 as 1000k instead of 1M."""
    assert engineering(Decimal(value), 28, places=places, fixed=fixed) == shown


def test_b9_display_requests_ignore_comments_and_pythons_in(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B9: "1 + 2 # show in hex" showed hex, and "1 in dec" (dec a list) was taken as a display request."""
    assert lines(run(app, capsys, '1 + 2 # show in hex')) == ['3']
    assert lines(run(app, capsys, 'dec = [1, 2, 3]', '1 in dec'))[-1] == 'True'
    assert lines(run(app, capsys, '255 as hex # a comment')) == ['0xFF']
    assert lines(run(app, capsys, '5 in hex')) == ['0x5']  # (no variable called hex: still a request)


@pytest.mark.parametrize(
    ('text', 'value'), [(' 123 ', Fraction(123)), ('1,234.5', Fraction(2469, 2)), ('1,000/3', Fraction(1000, 3))]
)
def test_b10_parse_number_accepts(text: str, value: Fraction) -> None:
    """B10 (part 1): surrounding spaces were "Invalid digit grouping"."""
    assert parse_number(text) == value


@pytest.mark.parametrize('text', ['1.2,3', '1/1,2', '1e1,0', '1,23'])
def test_b10_parse_number_refuses_misplaced_commas(text: str) -> None:
    """B10 (part 2): commas after a "." "/" or "e" were dropped: "1.2,3" read as 1.23, "1e1,0" as 1e10."""
    with pytest.raises(CalcError):
        parse_number(text)


def test_b11_seconds_that_round_up_carry(timed: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B11: 59.999... seconds showed as "0:00:591", and 1 second / 3 showed all 28 digits."""
    almost_a_minute = Fraction(60 * 10**29 - 1, 10**29)
    assert hms(almost_a_minute) == '0:01'
    assert clock_text(almost_a_minute) == '12:01am'
    run(timed, capsys, 'time')
    assert lines(run(timed, capsys, '1 second / 3'))[0] == '≈0:00:00.333333 (≈0.0056 minutes)'


# ----------------------------------------------------------------------------------------------
# Parsing, formatting and mode edges
# ----------------------------------------------------------------------------------------------


def test_b12_factorial_and_escaped_quotes_in_f_strings(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B12: "f'{5!}'" was a SyntaxError, and an escaped quote in a field made the f-string fall back to floats."""
    assert lines(run(app, capsys, "f'{5!}'", "f'{5! + 1}'", "f'{5!r}'")) == ['120', '121', "Decimal('5')"]
    assert lines(run(app, capsys, 'f\'{"a\\"b" + str(0.1 + 0.2)}\'')) == ['a"b0.3']


def test_b13_factorial_after_a_keyword(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B13: "not(3)!" wrapped the keyword: "__fact__(not(3))"."""
    assert lines(run(app, capsys, 'not(3)!', '1 if True else(3)!', '0 if False else(3)!')) == ['False', '1', '6']


@pytest.mark.parametrize('line', ['complex(1, 2) as hex', 'True as fraction', 'None as hex', '[1, 2j] as bin'])
def test_b14_requests_on_values_that_arent_numbers(app: App, capsys: pytest.CaptureFixture[str], line: str) -> None:
    """B14: "as hex" and "as fraction" were silently ignored on complex numbers, True/False and None."""
    out = run(app, capsys, line)
    assert out.startswith('Error: ') and ("can't be shown" in out or 'Only numbers' in out)


def test_b15_time_mode_copies_numbers_without_the_approximate_sign(
    timed: App, clipboard: FakeClipboard, capsys: pytest.CaptureFixture[str]
) -> None:
    """B15: "7:30 + 4:51 in hours as fraction 4" put "≈12 1/4" on the clipboard."""
    run(timed, capsys, 'time')
    assert lines(run(timed, capsys, '7:30 + 4:51 in hours as fraction 4'))[0] == '≈12 1/4 hours'
    assert clipboard.copies[-1] == '12 1/4'


def test_b16_augmented_assignment_with_a_conversion(timed: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B16 (part 1): "+= 1:00 in hours" was rewritten as "ans + (1:00 in hours)", which failed to parse."""
    run(timed, capsys, 'time', '1:30')
    assert lines(run(timed, capsys, '+= 1:00 in hours'))[0] == '2.5 hours'


@pytest.mark.parametrize(
    ('line', 'shown'), [('1/100 hour', '0:00:36 (0.6 minutes)'), ('1/1000 second', '0:00:00.001')]
)
def test_b16_fractions_with_long_denominators(
    timed: App, capsys: pytest.CaptureFixture[str], line: str, shown: str
) -> None:
    """B16 (part 2): "1/100 hour" was read as 1 / (100 hours), "Can't divide a number by a duration"."""
    run(timed, capsys, 'time')
    assert lines(run(timed, capsys, line))[0].startswith(shown)
    assert lines(run(timed, capsys, '100/3'))[0] == '33.33333333333333333333333333'  # still a division alone


def test_b17_splits_carry_when_places_rounds_up(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B17: at places 0, "5 ft 11.9 in to ft in" showed 5 ft 12 in."""
    in_mode(app, 'convert')
    assert lines(run(app, capsys, 'places 0', '5 ft 11.9 in to ft in'))[-1] == '5 ft 12 in = 6 ft 0 in'


def test_b18_negative_halves_round_away_from_zero(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B18 (part 1): "-0.25 as fraction 2" gave ≈0 while 0.25 gave ≈1/2."""
    assert lines(run(app, capsys, '0.25 as fraction 2', '-0.25 as fraction 2', '-0.75 as fraction 2')) == [
        '≈1/2',
        '≈-1/2',
        '≈-2/2',  # over the denominator given (B18 was the rounding, which still goes away from zero)
    ]


def test_b18_zero_padding_leaves_exponents_alone(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B18 (part 2): with "format default 5", 1E+40 showed as 00001E+40."""
    assert lines(run(app, capsys, 'format default 5', '1E+40', '42'))[-2:] == ['1E+40', '00042']


def test_b19_fuse_currents(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B19: "commas on" was ignored, 0.99999 A showed as 1000.0 mA, and "lp-mini"/"micro2" were coloured in
    pieces."""
    assert format_current(0.99999, Settings()) == '1.0 A'
    assert format_current(0.9994, Settings()) == '999.4 mA'
    in_mode(app, 'fuses')
    assert '6,451.6 A' in run(app, capsys, 'commas on', 'maxi 80 5000')
    mode = app.modes['fuses']
    assert mode.highlight('lp-mini 10 5')[0] == (lexing.KEYWORD, 'lp-mini')
    assert mode.highlight('micro2 10 5')[0] == (lexing.KEYWORD, 'micro2')


def test_b20a_help_on_a_command_of_several_other_modes(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B20 (a): "help sum" in convert or fuses mode showed only calc mode's sum."""
    for mode in ('convert', 'fuses'):
        out = run(in_mode(app, mode), capsys, 'help sum')
        assert 'a running total of results' in out and '(only in calc mode)' in out
        assert 'a running total of durations' in out and '(only in time mode)' in out


def test_b20b_completion_after_a_unit_with_a_digit(app: App) -> None:
    """B20 (b): "5 cm3 to " offered nothing, as the digit in cm3 looked like the start of another amount."""
    offered = [suggestion.text for suggestion in in_mode(app, 'convert').suggestions('5 cm3 to ', True)]
    assert 'mL' in offered and 'L' in offered and 'cm3' not in offered


def test_b20c_time_sum_preview_of_a_display_request(timed: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B20 (c): in time mode's sum mode, "as fraction" on its own previewed "(off by ...)", its second line."""
    run(timed, capsys, 'time', 'sum', '1:00:01')
    assert timed.preview('as fraction') == '= ≈1 hour'
    assert timed.preview('0:30') == 'Total: 1:30:01 (≈1.5003 hours)'


def test_b20d_preview_cleans_pasted_text_as_enter_does(app: App) -> None:
    """B20 (d): a pasted byte-order mark or no-break space gave no preview, though Enter worked."""
    assert app.preview('\ufeff1 + 2') == '= 3'
    assert app.preview('1\u00a0+ 2') == '= 3'


def test_b20e_bare_assignment(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B20 (e): "x =" was a raw SyntaxError, while "x +=" was explained."""
    assert 'No value given after "x ="' in run(app, capsys, 'x =')
    assert 'No value given after "x +="' in run(app, capsys, 'x +=')


def test_b20f_lambdas_are_recognised_by_their_syntax(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B20 (f): "f = (lambda x: x + 1)" wasn't recognised as a lambda, and "f = lambda_maker()" was."""
    run(app, capsys, 'f = (lambda x: x + 1)', 'lambda_maker = lambda: (lambda: 1)', 'g = lambda_maker()')
    out = run(app, capsys, 'vars')
    assert 'f = (lambda x: x + 1)' in out
    assert 'g = lambda_maker()' not in out and 'g = <function' in out


def test_b20g_imaginary_literals(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B20 (g): "1 + 2j" was "Invalid numeric literal", though complex results were supported."""
    assert lines(run(app, capsys, '1 + 2j'))[0] == '(1+2j)'
    assert lines(run(app, capsys, '1.5e3J * 1j'))[0] == '(-1500+0j)'


def test_b21_preview_never_runs_while_a_line_is_handled(app: App) -> None:
    """B21: the preview thread read the mode, settings and namespace without a lock, while the main thread
    could be changing them. Now a preview asked for mid-line is skipped."""
    held, release = threading.Event(), threading.Event()

    def handle_a_line() -> None:
        with app._lock:  # what App.handle holds
            held.set()
            release.wait(5)

    thread = threading.Thread(target=handle_a_line)
    thread.start()
    held.wait(5)
    try:
        assert app.preview('1 + 1') is None
    finally:
        release.set()
        thread.join()
    assert app.preview('1 + 1') == '= 2'


# ----------------------------------------------------------------------------------------------
# Usability
# ----------------------------------------------------------------------------------------------


def test_u1_highlighting(app: App) -> None:
    """U1: "_" (the last result) was coloured as a keyword, and "as fraction 16" as an unknown word."""
    assert app.highlight('_ + 1')[0] == ('', '_ + ')
    for mode in ('calc', 'convert', 'fuses'):
        in_mode(app, mode)
        fragments = app.highlight('5 as fraction 16')
        assert (lexing.KEYWORD, 'as') in fragments and (lexing.KEYWORD, 'fraction') in fragments
        assert fragments[-1] == (lexing.NUMBER, '16')
        assert all(style != lexing.UNKNOWN for style, _ in fragments)


def test_u2_ctrl_c_keeps_the_carried_number(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """U2: Ctrl+C at a prompt that started with a number carried from another mode lost the number."""
    reader = ScriptedReader('5', 'convert', KeyboardInterrupt(), 'exit')
    app.run(reader)
    capsys.readouterr()
    assert reader.defaults == ['', '', '5 ', '5 ']


def test_u3_time_mode_commas_completions_and_workdays(timed: App, capsys: pytest.CaptureFixture[str]) -> None:
    """U3: "1,000 hours" failed with commas on; Tab after "in" left out 24h, h:mm, months and years; and
    "5 workdays as fraction" blamed months."""
    run(timed, capsys, 'time', 'commas on')
    assert lines(run(timed, capsys, '1,000 hours'))[0] == '1000:00'
    offered = [s.text for s in timed.suggestions('5 hours in ', True)]
    assert {'24h', '12h', 'h:mm', 'h:mm:ss', 'months', 'years'} <= set(offered)
    assert 'Workdays depend on the date' in run(timed, capsys, '5 workdays as fraction')


def test_u4_fuse_ratings_offered_and_current_carried(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """U4: with a fuse type selected, typing a rating offered nothing; and the current wasn't carried to calc."""
    run(app, capsys, 'fuses', 'mini')
    assert [s.text for s in app.suggestions('1', False)] == ['10', '15']
    run(app, capsys, '10 5', 'calc')
    assert app.prefill.startswith('0.67289954')  # (in full: shown as 672.9 mA)


def test_u5_help_is_an_overview_with_topics(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """U5: "help" was 120+ lines, and "help <Tab>" only offered the current mode's commands."""
    for mode in ('calc', 'time', 'convert', 'fuses'):
        assert len(lines(run(in_mode(app, mode), capsys, 'help'))) < 45
    in_mode(app, 'calc')
    assert 'Bits and bytes' in run(app, capsys, 'help bits')
    topics = {text for text, _ in app._help_topics()}
    assert {'cal', 'units', 'math', 'bits', 'all', 'keys', 'as'} <= topics  # other modes' commands too


def test_u6_bitwise_widths_beyond_the_precision(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """U6: "(1 << 100) - 1" quietly lost its low bits at prec 28."""
    out = run(app, capsys, '(1 << 100) - 1')
    assert 'more digits than the precision (28), so its last digits were rounded away' in out
    assert '(1 << 100) - 1' in run(app, capsys, 'help bits')
    assert lines(run(app, capsys, 'prec 40', '(1 << 100) - 1'))[-1] == '1267650600228229401496703205375'


def test_u7_sum_mode_display_requests_show_the_total(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """U7: in sum mode "15 as hex" left the total in decimal, and "as hex" alone showed ans, not the total."""
    run(app, capsys, 'sum')
    assert lines(run(app, capsys, '15 as hex')) == ['Added 0xF to the total', 'Total: 0xF']
    run(app, capsys, '1')
    assert lines(run(app, capsys, 'as hex')) == ['Total: 0x10']


def test_u8_a_failing_enhanced_prompt_is_mentioned(app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    """U8: when prompt_toolkit couldn't start, calc silently fell back to the plain prompt."""
    monkeypatch.setattr(sys.stdin, 'isatty', lambda: True, raising=False)
    monkeypatch.setattr(sys.stdout, 'isatty', lambda: True, raising=False)
    monkeypatch.setitem(sys.modules, 'calc.terminal', None)  # as if prompt_toolkit weren't installed
    app.make_reader()
    assert app.reader_warning is not None and 'pip install prompt_toolkit' in app.reader_warning


def test_u8_the_warning_is_printed_at_the_start(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """U8 (part 2): the reason is shown under the intro."""
    app.reader_warning = '(the enhanced prompt failed: test)'
    app.run(ScriptedReader('exit'))
    assert '(the enhanced prompt failed: test)' in capsys.readouterr().out


def test_u6_the_note_ignores_flags_left_on_the_threads_context(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """U6 (part 2): the note relies on Decimal's Inexact flag, which a line must start without, whatever arithmetic
    has been done before in the thread's own context."""
    from decimal import Inexact, getcontext

    getcontext().flags[Inexact] = True
    try:
        assert lines(run(app, capsys, '1E+40')) == ['1E+40']
    finally:
        getcontext().clear_flags()
