"""One test per finding of "calc 2.5 — code review and audit" (bugs B1-B26, usability U1-U17).

Each test's docstring names the finding.
"""

import datetime as dt
import json
import sys
import threading
import time
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import pytest
from helpers import FakeClipboard, ScriptedReader, run, value_of

from calc.app import App, pasted_lines
from calc.modes.calc import CalcMode
from calc.modes.calc.compiler import recursion_room
from calc.modes.calc.engine import Evaluator
from calc.modes.calc.saves import SaveStore
from calc.modes.time import TimeMode
from calc.persistence import SettingsStore
from calc.settings import Settings

NOW = dt.datetime(2026, 11, 27, 12, 25, 0)
README = Path(__file__).resolve().parents[1] / 'README.md'


def lines(out: str) -> list[str]:
    return [line for line in out.splitlines() if line]


@pytest.fixture
def timed(app: App) -> App:
    mode = app.modes['time']
    assert isinstance(mode, TimeMode)
    mode.engine.now = lambda: NOW
    return app


@pytest.fixture
def saving(app: App, tmp_path: Path) -> Path:
    mode = app.modes['calc']
    assert isinstance(mode, CalcMode)
    mode.saves = SaveStore(tmp_path)
    return tmp_path


def in_mode(app: App, name: str) -> App:
    app.mode = app.modes[name]
    return app


def type_keys(chunks: list[str], copy: object = None) -> str:
    """Send keys to a real prompt_toolkit prompt, with pauses (as test_completion does)."""
    pytest.importorskip('prompt_toolkit')
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput

    from calc.terminal import Hooks, PromptReader

    with create_pipe_input() as pipe:
        hooks = Hooks(copy=copy) if callable(copy) else None
        reader = PromptReader(lambda text, explicit: [], None, hooks, console_input=pipe, console_output=DummyOutput())

        def feed() -> None:
            for chunk in chunks:
                time.sleep(0.2)
                pipe.send_text(chunk)

        threading.Thread(target=feed, daemon=True).start()
        return reader.read('>>> ')


# ----------------------------------------------------------------------------------------------
# Bugs that gave wrong results
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('line', 'shown'),
    [
        ('1.99999 h to h min', '2 h = 2 h 0 min'),  # (the input is shown at places 2 too)
        ('71.999 in to ft in', '72 in = 6 ft 0 in'),
    ],
)
def test_b1_a_split_never_shows_a_whole_unit_as_the_remainder(
    app: App, capsys: pytest.CaptureFixture[str], line: str, shown: str
) -> None:
    """B1: at places 2, "1.99999 h to h min" gave 1 h 60 min, and "71.999 in to ft in" 5 ft 12 in."""
    run(in_mode(app, 'convert'), capsys, 'places 2')
    assert lines(run(app, capsys, line)) == [shown]


def test_b1_with_as_fraction_and_the_precision(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B1 (part 2): "as fraction" without a denominator, and the precision, could do the same."""
    in_mode(app, 'convert')
    assert lines(run(app, capsys, '71.9999 in to ft in as fraction')) == ['71.9999 in = ≈6 ft 0 in']
    assert lines(run(app, capsys, '0.99999999999999999999999999999999 h to h min')) == ['1 h = 1 h 0 min']


def test_b2_overview_when_every_common_unit_was_typed(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B2: "1 deg 1 rad 1 turn" (and "1 N 1 lbf 1 kgf") gave IndexError: list index out of range."""
    out = run(in_mode(app, 'convert'), capsys, '1 N 1 lbf 1 kgf')
    assert lines(out)[0] == '1 N 1 lbf 1 kgf is:' and len(lines(out)) == 4


@pytest.mark.parametrize(('value', 'shown'), [('999.96', '1k'), ('999960', '1M'), ('0.00099996', '1m')])
def test_b3_engineering_moves_to_the_next_prefix(
    app: App, capsys: pytest.CaptureFixture[str], value: str, shown: str
) -> None:
    """B3: with format eng and places 1, 999.96 showed as 1000 and 999960 as 1000k."""
    assert lines(run(app, capsys, 'format eng', 'places 1', value))[-1] == shown


def test_b4_radians_at_high_precision(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B4: the radian's factor used pi to 60 digits, so at prec 100 "1 rad to deg" was wrong after ~52 digits."""
    exact = '57.29577951308232087679815481410517033240547246656432154916024386120284714832155263244096899585111094'
    in_mode(app, 'convert')
    assert lines(run(app, capsys, 'prec 100', '1 rad to deg'))[-1] == f'1 rad = {exact} deg'
    assert lines(run(app, capsys, 'prec 28', '1 rad to deg'))[-1] == f'1 rad = {exact[:29]} deg'


def test_b5_an_aliased_pi_follows_the_precision(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B5: after "from math import pi as P", P stayed at 16 digits whatever the precision."""
    pi_50 = '3.1415926535897932384626433832795028841971693993751'
    run(app, capsys, 'from math import pi as P')
    assert lines(run(app, capsys, 'P')) == ['3.141592653589793238462643383']
    assert lines(run(app, capsys, 'prec 50', 'P'))[-1] == pi_50
    assert 'from math import pi as P' in run(app, capsys, 'vars')  # still listed as the import it was
    assert lines(run(app, capsys, 'P = 3', 'prec 60', 'P'))[-1] == '3'  # one of your own is left alone


def test_b6_saved_lambdas_keep_the_settings_they_were_typed_under(
    app: App, capsys: pytest.CaptureFixture[str], saving: Path
) -> None:
    """B6: a lambda saved with "suffix financial" ("1m" a million) came back with "1m" a thousandth."""
    run(app, capsys, 'suffix financial', 'f = lambda x: x * 1m', 'save t')
    saved = json.loads((saving / 't.json').read_text(encoding='utf-8'))['variables']['f']
    assert saved == {
        'type': 'lambda',
        'source': 'lambda x: x * 1m',
        'suffixes': 'financial',
        'commas': False,
        'decimal': True,
    }
    run(app, capsys, 'suffix metric', 'reset', 'load t')
    assert lines(run(app, capsys, 'f(2)')) == ['2000000']


def test_b6_older_save_files_still_load(app: App, capsys: pytest.CaptureFixture[str], saving: Path) -> None:
    """B6 (part 2): a set saved before 2.5 (no settings with the lambda) loads with the current settings."""
    old = {'version': 1, 'variables': {'f': {'type': 'lambda', 'source': 'lambda x: x * 2k'}}}
    (saving / 'old.json').write_text(json.dumps(old), encoding='utf-8')
    assert lines(run(app, capsys, 'load old', 'f(1)'))[-1] == '2000'


@pytest.mark.parametrize('name', ['prev', '__', 'ans', '_'])
def test_b7_result_names_cant_be_assigned(app: App, capsys: pytest.CaptureFixture[str], name: str) -> None:
    """B7: "prev = 3" said "Set prev to 3", but prev was overwritten at once, and stayed the result before."""
    out = run(app, capsys, '5', f'{name} = 3')
    assert f'"{name}" is always the' in out and "can't be assigned" in out


@pytest.mark.parametrize('line', ['-0.25 as fraction 2', '-0.75 as fraction 2'])
def test_b8_negative_halves_mirror_positive_ones(app: App, capsys: pytest.CaptureFixture[str], line: str) -> None:
    """B8: floor(x * n + 1/2) rounded negative halves toward +infinity: -0.25 to 0 and -0.75 to -1/2."""
    positive = lines(run(app, capsys, line.removeprefix('-')))[0]
    assert lines(run(app, capsys, line))[0] == positive.replace('≈', '≈-')
    in_mode(app, 'convert')
    assert lines(run(app, capsys, '-0.25 in to in as fraction 2')) == ['-0.25 in = ≈-1/2 in']


def test_b9_huge_integer_results_are_refused(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B9: ints (decimal off, or from int()) could grow past the 100,000-digit limit through * + - //, and showing
    one took minutes in a single C call."""
    run(app, capsys, 'decimal off', 'x = 10**99999')
    start = time.perf_counter()
    assert 'more than 100,000 digits' in run(app, capsys, 'x * x')
    assert 'more than 100,000 digits' in run(app, capsys, 'x * 10 + x * 10')
    assert app.preview('x * x') is None
    assert time.perf_counter() - start < 2


def test_b9_long_integers_show_quickly(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B9 (part 2): showing a 100,000-digit int went through Decimal(int), which takes time growing with the square
    of the length; it's now written out by Python's fast conversion."""
    run(app, capsys, 'decimal off')
    start = time.perf_counter()
    out = run(app, capsys, '10**99999 + 7')
    assert time.perf_counter() - start < 1
    assert out.strip().endswith('0007') and len(out.strip()) == 100_000


def test_b10_zero_padding_is_capped(app: App, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    """B10: "format hex 50000000" was accepted and saved, and "5 as hex 99999999999" asked for 100 billion zeros."""
    assert 'at most 1,024 digits' in run(app, capsys, 'format hex 50000000')
    assert 'at most 1,024 digits' in run(app, capsys, '5 as hex 99999999999')
    path = tmp_path / 'settings.json'
    path.write_text(json.dumps({'version': 1, 'settings': {'format': 'hex 50000000'}}), encoding='utf-8')
    settings = Settings()
    warnings = SettingsStore(path).load(settings)
    assert settings.pad == 0 and 'at most 1,024 digits' in warnings[0]


def test_b11_numbers_beyond_float_range_are_carried(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B11: after 1E+400, switching to convert mode started with an empty prompt (math.isfinite made it a float)."""
    run(app, capsys, '1E+400', 'convert')
    assert app.prefill == '1E+400 '


def test_b12_range_is_still_the_class(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B12: range was replaced by a wrapper function, so isinstance(x, range) raised TypeError."""
    assert lines(run(app, capsys, 'isinstance(range(3), range)', 'type(range(3)) is range')) == ['True', 'True']
    assert lines(run(app, capsys, 'list(range(5))', 'range(2, 10, 3)[1]')) == ['[0, 1, 2, 3, 4]', '5']


def test_b13_fractions_are_added_in_sum_mode(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B13: a Fraction in sum mode was "not a number, so not added to the sum"."""
    run(app, capsys, 'from fractions import Fraction', 'sum')
    assert lines(run(app, capsys, 'Fraction(1, 4)')) == ['Added 0.25 to the total', 'Total: 0.25']


def test_b14_time_mode_rounds_fractional_seconds(timed: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B14: "1:00 / 7" showed 0:08:34.2857142857142857142857142857."""
    run(timed, capsys, 'time')
    assert lines(run(timed, capsys, '1:00 / 7'))[0] == '≈0:08:34.285714 (≈8.5714 minutes)'
    assert lines(run(timed, capsys, '9am + 1 hour / 7'))[0] == '≈9:08:34.285714am'
    assert lines(run(timed, capsys, 'places 2', '1:00 / 7'))[-1] == '≈0:08:34.29 (8.57 minutes)'
    assert lines(run(timed, capsys, 'places off', '0:00:01.5 * 3'))[-1].startswith('0:00:04.5')  # exact: no ≈


def test_b15_cal_reads_two_digit_years_like_dates_do(timed: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B15: "cal 5/99" showed May 2099, while 5/16/99 is 1999 everywhere else."""
    out = lines(run(timed, capsys, 'time', 'cal 5/99'))
    assert 'May 1999' in out[-9] and out[-1] == '(99 read as 1999)'


def test_b16_the_status_bar_is_redrawn_on_a_timer() -> None:
    """B16: prompt_toolkit only redrew the status bar on a key press, so time mode's clock stopped."""
    pytest.importorskip('prompt_toolkit')
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput

    from calc.terminal import STATUS_REFRESH, Hooks, PromptReader

    with create_pipe_input() as pipe:
        reader = PromptReader(
            lambda text, explicit: [],
            None,
            Hooks(status=lambda: 'x'),
            console_input=pipe,
            console_output=DummyOutput(),
        )
        assert reader._session.refresh_interval == STATUS_REFRESH > 0


def test_b17_pasted_lines_run_in_turn(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B17: pasting several lines, or one Excel cell then typing more, gave a SyntaxError."""
    assert lines(run(app, capsys, '12.5\r\n * 2'))[-1] == '25'  # (a cell, then "* 2" typed after it)
    out = lines(run(app, capsys, '1\n2\n3'))
    assert out == ['>>> 1', '1', '>>> 2', '2', '>>> 3', '3']
    assert lines(run(app, capsys, '12.5\r\n')) == ['12.5']
    assert pasted_lines('1 +\n2\n10\n-5') == ['1 + 2', '10', '-5']  # a sign starts a line of its own


def test_b17_a_pasted_column_adds_up_in_sum_mode(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B17 (part 2, and the review's feature idea): a pasted column of numbers adds each one to the total."""
    run(app, capsys, 'sum')
    assert lines(run(app, capsys, '10\r\n20.5\r\n-5\r\n'))[-1] == 'Total: 25.5'


def test_b17_bracketed_paste_drops_a_final_line_break() -> None:
    """B17 (part 3): at the prompt, the line break after a pasted cell is dropped as it's pasted."""
    from calc.terminal import pasted_text

    assert pasted_text('12.5\r\n') == '12.5'
    assert pasted_text('1\r\n2\r\n') == '1\n2'
    assert type_keys(['\x1b[200~12.5\r\n\x1b[201~', ' * 2\r']) == '12.5 * 2'


@pytest.mark.parametrize('decimal', ['on', 'off'])
def test_b18_log_base_one_is_explained(app: App, capsys: pytest.CaptureFixture[str], decimal: str) -> None:
    """B18: "log(5, 1)" gave an unexplained "ZeroDivisionError: division by zero"."""
    out = run(app, capsys, f'decimal {decimal}', 'log(5, 1)')
    assert "log(5, 1) isn't defined: log() can't use 1 as a base" in out


def _eastern(moment: dt.datetime) -> dt.timedelta:
    """US Eastern time in 2026: daylight saving time ends at 2am on November 1."""
    return dt.timedelta(hours=-4 if moment < dt.datetime(2026, 11, 1, 2) else -5)


def test_b19_spans_across_a_daylight_saving_change_are_noted(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B19: on 11/1/2026 at 10am, "since 12:00am" said 10 hours when 11 had passed (clock arithmetic)."""
    mode = app.modes['time']
    assert isinstance(mode, TimeMode)
    mode.engine.offset = _eastern
    mode.engine.now = lambda: dt.datetime(2026, 11, 1, 10, 0)
    out = lines(run(app, capsys, 'time', 'since 12:00am'))
    assert out[-2:] == ['10:00', '(the clocks go back in between, so 11:00 of real time lies between them)']
    mode.engine.now = lambda: dt.datetime(2026, 10, 31, 12, 0)
    out = lines(run(app, capsys, 'now + 24 hours'))
    assert out[-1] == '(the clocks go back in between, so that is 25:00 of real time from 10/31/2026 12:00pm)'
    assert len(lines(run(app, capsys, 'now + 1 day'))) == 1  # a calendar day: the same clock time, no note
    assert len(lines(run(app, capsys, '5/16/26 9:30am - 5/1/26 9:30am'))) == 1  # no change in between


def test_b20_the_preview_stops_long_loops(app: App) -> None:
    """B20: the preview ran nested comprehensions to the end: "len([0 for a in 'x'*3000 for b in 'x'*3000])" took
    6 seconds on the background thread."""
    start = time.perf_counter()
    assert app.preview("len([0 for a in 'x'*3000 for b in 'x'*3000])") is None
    assert time.perf_counter() - start < 2
    assert app.preview('sum(x for x in range(1000))') == '= 499500'  # a short loop is still previewed
    assert sys.gettrace() is None  # the time limit's trace function is gone afterwards


def test_b21_the_recursion_limit_is_shared_safely() -> None:
    """B21: the preview's and the main thread's recursion_room() could interleave, one putting back 1,000 while the
    other relied on 2,000, or leaving it at 2,000 for good."""
    before = sys.getrecursionlimit()
    inside, outer_left, done = threading.Event(), threading.Event(), threading.Event()
    seen: list[int] = []

    def preview_thread() -> None:
        with recursion_room():
            inside.set()
            outer_left.wait(5)
            seen.append(sys.getrecursionlimit())  # the main thread has left its block: still raised?
        done.set()

    thread = threading.Thread(target=preview_thread)
    with recursion_room():
        thread.start()
        inside.wait(5)
    outer_left.set()
    done.wait(5)
    thread.join()
    assert seen == [max(before, 2000)]
    assert sys.getrecursionlimit() == before


def test_b22_undo_takes_back_changes_made_in_place(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B22: "L.append(3)" couldn't be undone (it returns None, so it wasn't a step, and snapshots were shallow)."""
    run(app, capsys, 'L = [1, 2]', 'M = L', 'L.append(3)')
    assert 'Undid "L.append(3)"' in run(app, capsys, 'undo')
    assert lines(run(app, capsys, 'L', 'M is L', 'M')) == ['[1, 2]', 'True', '[1, 2]']  # put back in place
    run(app, capsys, 'd = {"a": [1]}', 'd["a"].append(2)', 'undo')
    assert lines(run(app, capsys, 'd')) == ["{'a': [1]}"]


def test_b22_big_containers_arent_copied(engine: Evaluator) -> None:
    """B22 (part 2): only containers of plain values up to 1,000 items are copied for undo."""
    engine.evaluate('big = list(range(5000))')
    engine.evaluate('small = [1, [2, 3]]')
    contents = engine.snapshot().contents
    assert 'small' in contents and 'big' not in contents


def test_b23_two_windows_dont_undo_each_others_settings(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """B23: each save wrote every setting from that window's memory, so window B's "places 2" undid A's "prec 50"."""
    path = tmp_path / 'settings.json'
    first = App(Settings(), copier=FakeClipboard(), store=SettingsStore(path))
    second = App(Settings(), copier=FakeClipboard(), store=SettingsStore(path))
    run(first, capsys, 'prec 50')
    run(second, capsys, 'places 2')
    saved = json.loads(path.read_text(encoding='utf-8'))['settings']
    assert saved['prec'] == '50' and saved['places'] == '2'


@pytest.mark.parametrize(
    'source',
    ["__import__('os').getcwd()", "lambda x=__import__('os'): x", 'lambda x=(y := 5): x', '[1, 2]'],
)
def test_b24_load_only_makes_plain_lambdas(
    app: App, capsys: pytest.CaptureFixture[str], saving: Path, source: str
) -> None:
    """B24: "load" evaluated whatever a "lambda" entry held, so a damaged or hand-edited file could run any code."""
    entry = {'version': 1, 'variables': {'f': {'type': 'lambda', 'source': source}}}
    (saving / 'odd.json').write_text(json.dumps(entry), encoding='utf-8')
    out = run(app, capsys, 'load odd')
    assert 'Could not load f: not a lambda' in out
    assert 'f' not in app.modes['calc'].engine.variables()  # type: ignore[attr-defined]


@pytest.mark.parametrize(('line', 'error'), [('(mod := 3)', 'special meaning'), ('(prev := 3)', 'is always the')])
def test_b25_walrus_gets_the_name_checks(app: App, capsys: pytest.CaptureFixture[str], line: str, error: str) -> None:
    """B25: "(mod := 3)" made a variable called mod, a reserved name."""
    assert error in run(app, capsys, line)
    assert lines(run(app, capsys, '(y := 3) + 1', 'y')) == ['4', '3']


def test_b26_complex_literals(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """B26: "2+3j" was "Invalid numeric literal", with decimal on or off."""
    out = lines(run(app, capsys, '2+3j'))
    assert out == [
        '(2+3j)',
        "(Decimal arithmetic couldn't do part of this, so floats were used there: about 16 significant digits)",
    ]
    assert lines(run(app, capsys, 'decimal off', '2+3j'))[-1] == '(2+3j)'


# ----------------------------------------------------------------------------------------------
# Usability
# ----------------------------------------------------------------------------------------------


def test_u1_ctrl_z_and_ctrl_w_edit_instead_of_quitting() -> None:
    """U1: Ctrl+Z and Ctrl+W quit at once, losing every variable. Now Ctrl+Z undoes typing and Ctrl+W deletes a
    word, as in other programs; Ctrl+D on an empty line still leaves."""
    assert type_keys(['abc', '\x1a', '\r']) == 'ab'
    assert type_keys(['one two', '\x17', '\r']) == 'one '
    with pytest.raises(EOFError):
        type_keys(['\x04'])


def test_u2_ctrl_c_copies_and_keeps_the_line() -> None:
    """U2: Ctrl+C threw away the line being typed (and then copied the last result)."""
    copied: list[str] = []
    assert type_keys(['1 + 2', '\x03', ' + 3\r'], copy=lambda: copied.append('copied')) == '1 + 2 + 3'
    assert copied == ['copied']


@pytest.mark.parametrize(
    ('line', 'shown'),
    [('sin(pi)', '0'), ('tan(pi/4)', '1'), ('cos(pi/3)', '0.5'), ('sin(1)', '0.8414709848078965066525023216')],
)
def test_u3_trigonometry_at_full_precision(
    app: App, capsys: pytest.CaptureFixture[str], line: str, shown: str
) -> None:
    """U3: float-only functions gave results that looked exact: sin(pi) was 1.2246467991473532E-16. Trigonometric
    and hyperbolic functions are now worked out in Decimal, to the precision setting."""
    assert lines(run(app, capsys, line)) == [shown]


def test_u3_results_from_floats_are_marked(
    app: App, capsys: pytest.CaptureFixture[str], clipboard: FakeClipboard
) -> None:
    """U3 (part 2): what still works in floats (gamma, erf, ...) is marked "≈", with a note."""
    out = lines(run(app, capsys, 'gamma(0.5)'))
    assert out == [
        '≈1.7724538509055159',
        '(gamma() works in floats, so this is accurate to about 16 significant digits)',
    ]
    assert clipboard.copies[-1] == '1.7724538509055159'  # copied without the mark
    assert lines(run(app, capsys, 'gamma(5)')) == ['24']  # a whole number a float holds exactly isn't marked


def test_u4_command_words_can_be_variables(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """U4: "width = 5" was refused; it's allowed now, with a note that on its own "width" still runs the command."""
    out = run(app, capsys, 'width = 5')
    assert 'Set width to 5' in out and '"width" is also a command' in out
    assert lines(run(app, capsys, 'width + 1', 'width * 2')) == ['6', '10']
    assert 'Register width is currently off' in run(app, capsys, 'width')
    assert 'Register width is now 32 bits' in run(app, capsys, 'width 32')


def test_u5_deleting_and_overwriting_saved_sets_ask_first(
    app: App, capsys: pytest.CaptureFixture[str], saving: Path
) -> None:
    """U5: "delete work" deleted a saved set at once (one letter from "del"), and "save work" replaced one."""
    run(app, capsys, 'x = 1', 'save work')
    assert 'Delete the 1 variable saved as "work" on' in run(app, capsys, 'delete work')
    assert '(Cancelled)' in run(app, capsys, 'n')
    assert (saving / 'work.json').exists()
    assert 'Replace the 1 variable saved as "work"' in run(app, capsys, 'x = 2', 'save work')
    run(app, capsys, 'no')
    assert lines(run(app, capsys, 'reset', 'load work', 'x'))[-1] == '1'  # not replaced
    run(app, capsys, 'saves delete work', 'y')
    assert not (saving / 'work.json').exists()


@pytest.mark.parametrize(
    'topic', ['math', 'bits', 'numbers', 'suffixes', 'percent', 'variables', 'sum', 'commas', 'display', 'as', 'keys']
)
def test_u6_help_sections_by_name(app: App, capsys: pytest.CaptureFixture[str], topic: str) -> None:
    """U6: help was 196 lines in calc mode, and "help math", "help bits", "help as" said "No help on ..."."""
    out = run(app, capsys, f'help {topic}')
    assert 'No help' not in out and 'Error' not in out and len(lines(out)) < 40


def test_u6_plain_help_is_one_screen(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """U6 (part 2): plain "help" is an overview listing the topics; "help all" has everything."""
    overview = run(app, capsys, 'help')
    assert len(lines(overview)) < 40 and '"help math"' in overview and '"help all"' in overview
    assert len(lines(run(app, capsys, 'help all'))) > 150


def test_u7_did_you_mean(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """U7: "hepl" gave only "NameError: name 'hepl' is not defined"."""
    assert '(did you mean "help"?)' in run(app, capsys, 'hepl')
    run(app, capsys, 'velocity = 3')
    assert '"velocity"' in run(app, capsys, 'velocty')
    assert 'did you mean' not in run(app, capsys, 'qqqqqq')


@pytest.mark.parametrize(
    ('line', 'shown'),
    [
        ('5 km in mi', '5 km = 3.106855961186669848087170922 mi'),
        ('5 ft in in', '5 ft = 60 in'),
        ('5 in in cm', '5 in = 12.7 cm'),
        ('5 ft + 3 in to cm', '5 ft 3 in = 160.02 cm'),
        ('1 h - 10 min to min', '1 h - 10 min = 50 min'),
        ('2*3 m to ft', '6 m = 19.68503937007874015748031496 ft'),
        ('(1 + 2) * 2 ft to in', '6 ft = 72 in'),
        ('km to mi', '1 km = 0.6213711922373339696174341844 mi'),
    ],
)
def test_u8_convert_mode_phrasing(app: App, capsys: pytest.CaptureFixture[str], line: str, shown: str) -> None:
    """U8: convert mode was strict: "5 km in mi", "5 ft + 3 in to cm", "2*3 m to ft" and "km to mi" all failed."""
    assert lines(run(in_mode(app, 'convert'), capsys, line)) == [shown]


def test_u8_ans_in_convert_mode(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """U8 (part 2): "ans m to ft" wasn't possible."""
    run(in_mode(app, 'convert'), capsys, '5 km to m')
    assert lines(run(app, capsys, 'ans cm to in')) == ['5000 cm = 1968.503937007874015748031496 in']
    assert lines(run(app, capsys, 'in km')) == ['1968.503937007874015748031496 in = 0.05 km']  # "in" on its own too


@pytest.mark.parametrize(
    ('line', 'shown'),
    [
        ('in 5 minutes', '11/27/2026 12:30pm (Friday)'),
        ('in 3 days', '11/30/2026 (Monday)'),
        ('in 2 hours 30 minutes', '11/27/2026 2:55pm (Friday)'),
    ],
)
def test_u9_in_a_duration_is_from_now(timed: App, capsys: pytest.CaptureFixture[str], line: str, shown: str) -> None:
    """U9: "in 5 minutes" said "There is no previous result to convert"."""
    run(timed, capsys, 'time')
    assert lines(run(timed, capsys, line)) == [shown]


def test_u9_in_still_converts_the_last_result(timed: App, capsys: pytest.CaptureFixture[str]) -> None:
    """U9 (part 2): "in hours", and "in 24h" after a time of day, still convert the last result."""
    run(timed, capsys, 'time', '1:30')
    assert lines(run(timed, capsys, 'in minutes'))[0] == '90 minutes'
    run(timed, capsys, '9pm')
    assert lines(run(timed, capsys, 'in 24 hours')) == ['21:00']


def test_u10_fuses_near_the_rated_drop(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """U10: a 10 A MINI at 108 mV gave "roughly 10.0 A", and at 109 mV a range and a red overload warning, though
    real fuses vary from the typical drop by much more than 1%."""
    in_mode(app, 'fuses')
    out = lines(run(app, capsys, 'mini 10 109'))
    assert out[1] == 'Current drawn by a  10 A  mini fuse dropping 109 mV is about 10.0 A, its rating'
    assert 'more than the fuse' not in ''.join(out)
    assert 'between 10.0 A and 11.0 A' in run(app, capsys, '10 119')  # more than 10% over: a range again


def test_u10_drops_in_volts(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """U10 (part 2): the drop can be given in volts ("0.005V") as well as millivolts."""
    in_mode(app, 'fuses')
    assert lines(run(app, capsys, 'mini 10 0.005V'))[-1] == lines(run(app, capsys, 'mini 10 5 mV'))[-1]


@pytest.mark.parametrize('mode', ['convert', 'time'])
def test_u11_precision_shown_where_it_matters(app: App, capsys: pytest.CaptureFixture[str], mode: str) -> None:
    """U11: convert and time modes didn't show prec or commas, which both shape their results."""
    assert 'prec 28' in run(app, capsys, mode)  # the intro's settings
    run(app, capsys, 'prec 50', 'commas on')
    status = app.status_line()
    assert 'prec 50' in status and 'commas' in status


def test_u12_autosave(capsys: pytest.CaptureFixture[str]) -> None:
    """U12: variables were lost on quitting unless saved by hand. "autosave on" saves them as they change, and
    loads them when calc next starts."""
    first = App(Settings(clipboard=False), copier=FakeClipboard())
    run(first, capsys, 'autosave on', 'x = 42', 'f = lambda n: n * 2')
    second = App(Settings(clipboard=False, autosave=True), copier=FakeClipboard())
    second.run(ScriptedReader('f(x)', 'exit'))
    out = capsys.readouterr().out
    assert 'Loaded 2 variables from last time (autosave is on): x, f' in out
    assert '84' in out


def test_u12_autosave_is_off_by_default(capsys: pytest.CaptureFixture[str]) -> None:
    """U12 (part 2): nothing is saved or loaded unless autosave is on."""
    run(App(Settings(clipboard=False), copier=FakeClipboard()), capsys, 'x = 1')
    second = App(Settings(clipboard=False, autosave=True), copier=FakeClipboard())
    second.run(ScriptedReader('exit'))
    assert 'Loaded' not in capsys.readouterr().out


def test_u13_switching_back_shows_a_short_intro(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """U13: every switch printed the full intro (4 or 5 lines)."""
    assert 'Settings:' in run(app, capsys, 'time')
    run(app, capsys, 'calc')
    again = lines(run(app, capsys, 'time'))
    assert 'Settings:' not in ''.join(again) and again[0] == 'Time and Date Calculator (time mode)'


def test_u14_double_factorial_note_once(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """U14: "3!!" is 720 ((3!)!), which can be taken for the double factorial; the first time, a note says so."""
    out = lines(run(app, capsys, '3!!'))
    assert out[0] == '720' and 'not the double factorial' in out[1]
    assert lines(run(app, capsys, '3!!')) == ['720']


def test_u15_settings_reset_asks_first(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """U15: "settings reset" was immediate and couldn't be undone."""
    run(app, capsys, 'prec 50', 'places 2')
    out = run(app, capsys, 'settings reset')
    assert 'These would change: prec 50, places 2' in out
    run(app, capsys, 'no')
    assert app.settings.precision == 50
    assert 'they were: prec 50, places 2' in run(app, capsys, 'settings reset', 'y')
    assert app.settings.precision == 28


def test_u16_a_bare_hh_mm_beside_a_unit(timed: App, capsys: pytest.CaptureFixture[str]) -> None:
    """U16: "9:30 + 2 hours" is 11:30 as a duration; the note now also says how to write a time of day."""
    out = lines(run(timed, capsys, 'time', '9:30 + 2 hours'))
    assert out[-1] == (
        '(9:30 read as 9 hours 30 minutes, not minutes and seconds; for a time of day, write 9:30am or 9:30pm)'
    )
    assert 'time of day' not in run(timed, capsys, '7:30 + 4:51 in hours')  # two durations: no such hint


def test_u17_readme_explains_installing_the_calc_command() -> None:
    """U17: pyproject.toml declares a "calc" script; the README now says how to install it."""
    text = README.read_text(encoding='utf-8')
    assert 'pip install -e .' in text and '\ncalc\n' in text


# ----------------------------------------------------------------------------------------------
# (shared check: the fixtures leave no trace)
# ----------------------------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _no_trace_left() -> Iterator[None]:
    yield
    assert sys.gettrace() is None


def test_value_of_helper_still_works(engine: Evaluator) -> None:
    """(A sanity check of the helpers this file relies on.)"""
    assert value_of(engine, '1 + 1') == Decimal(2)
