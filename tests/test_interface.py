"""The interactive prompt's 2.4 additions: carrying numbers between modes (#62), copy variants (#64),
status bar (#58), live preview (#56), colouring (#57) and history search (#59)."""

import pytest
from helpers import FakeClipboard, ScriptedReader, run

from calc.app import App


def defaults_after(app: App, *lines: str) -> list[str]:
    """What each prompt started with, while `lines` were entered."""
    reader = ScriptedReader(*lines, 'exit')
    app.run(reader)
    return reader.defaults


# ----------------------------------------------------------------------------------------------
# #62: a plain number carries between calc and convert
# ----------------------------------------------------------------------------------------------


def test_calc_to_convert(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    del capsys
    defaults = defaults_after(app, '1/3', 'convert')
    assert defaults == ['', '', '0.3333333333333333333333333333 ']


def test_full_precision_not_the_display(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    del capsys
    defaults = defaults_after(app, 'places 2', '2/3', 'convert')
    assert defaults[-1] == '0.6666666666666666666666666667 '


def test_convert_to_calc(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    del capsys
    defaults = defaults_after(app, 'convert', '5 ft to m', 'calc')
    assert defaults[-1] == '1.524 '


@pytest.mark.parametrize(
    'lines',
    [
        ('convert', '5 ft 9 in to cm', 'to ft in', 'calc'),  # a split result
        ('"text"', 'convert'),
        ('[1, 2]', 'convert'),
        ('True', 'convert'),
        ('time', '9:30am + 1:00', 'calc'),  # only calc and convert
        ('2 + 2', 'time'),
        ('2 + 2', 'fuses', 'convert'),  # the number was left behind in calc
        ('convert',),  # no result yet
    ],
)
def test_nothing_carried(app: App, lines: tuple[str, ...]) -> None:
    defaults = defaults_after(app, *lines)
    assert set(defaults) == {''}


def test_carried_only_once(app: App) -> None:
    defaults = defaults_after(app, '42', 'convert', '42 ft to m', 'units')
    assert defaults == ['', '', '42 ', '', '']


# ----------------------------------------------------------------------------------------------
# #64: copy raw and copy formatted
# ----------------------------------------------------------------------------------------------


def test_copy_variants(app: App, capsys: pytest.CaptureFixture[str], clipboard: FakeClipboard) -> None:
    run(app, capsys, 'places 2', 'commas on', '1234567/3')
    run(app, capsys, 'copy')
    assert clipboard.copies[-1] == '411,522.33'
    run(app, capsys, 'copy raw')
    assert clipboard.copies[-1] == '411522.3333333333333333333333'  # no commas, no rounding
    run(app, capsys, 'copy formatted')
    assert clipboard.copies[-1] == '411,522.33'
    run(app, capsys, 'pi as fraction')
    run(app, capsys, 'copy raw')
    assert clipboard.copies[-1] == '3.141592653589793238462643383'  # no ≈, and not the fraction
    run(app, capsys, 'copy formatted')
    assert clipboard.copies[-1] == '≈355/113'  # the note under it isn't part of the line
    run(app, capsys, '[1/3, 2]')
    run(app, capsys, 'copy raw')
    assert clipboard.copies[-1] == '[0.3333333333333333333333333333, 2]'


def test_copy_variants_in_time_mode(app: App, capsys: pytest.CaptureFixture[str], clipboard: FakeClipboard) -> None:
    run(app, capsys, 'time', '7:30 + 4:51')
    run(app, capsys, 'copy raw')
    assert clipboard.copies[-1] == '12:21'  # not a number: the same as "copy"
    run(app, capsys, 'copy formatted')
    assert clipboard.copies[-1] == '12:21 (12.35 hours)'
    run(app, capsys, '8:00 / 0:20 * 1.5', 'places 2')
    run(app, capsys, '1:20 in hours', 'copy raw')
    assert clipboard.copies[-1] == '1.333333333333333333333333333'


def test_copy_variant_errors(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert 'Nothing to copy yet' in run(app, capsys, 'copy raw')
    assert 'Error: Expected "copy", "copy raw" or "copy formatted"' in run(app, capsys, 'copy sideways')


def test_copy_after_a_command_copies_what_it_set(
    app: App, capsys: pytest.CaptureFixture[str], clipboard: FakeClipboard
) -> None:
    run(app, capsys, '100', 'sum', '5', 'sum')  # turning sum mode off sets the final sum to copy
    run(app, capsys, 'copy raw')
    assert clipboard.copies[-1] == '5'


# ----------------------------------------------------------------------------------------------
# #58: the status bar
# ----------------------------------------------------------------------------------------------


def test_status_bar_in_calc_mode(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert app.status_line() == 'calc mode  ·  prec 28'
    run(app, capsys, 'places 2', 'format hex 8', 'width 32', 'commas on', 'decimal off', 'suffix financial')
    assert app.status_line() == (
        'calc mode  ·  prec 28  ·  places 2  ·  format hex 8  ·  width 32  ·  commas  ·  decimal off'
        '  ·  financial suffixes'
    )
    run(app, capsys, 'settings reset', 'y', 'sum', '5', 'preview off')  # (reset asks first since 2.5)
    assert app.status_line() == 'calc mode  ·  prec 28  ·  sum 5  ·  2 undo steps  ·  preview off'


def test_status_bar_in_other_modes(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    import datetime as dt

    from calc.modes.time import TimeMode

    time_mode = app.modes['time']
    assert isinstance(time_mode, TimeMode)
    time_mode.engine.now = lambda: dt.datetime(2026, 11, 26, 14, 40, 12)
    run(app, capsys, 'time')
    assert app.status_line() == 'time mode  ·  Thu 11/26/2026 2:40pm'
    run(app, capsys, 'clock 24', 'sum', '7:30')
    assert app.status_line() == 'time mode  ·  Thu 11/26/2026 14:40  ·  24-hour clock  ·  sum 7:30  ·  2 undo steps'
    run(app, capsys, 'convert')
    assert app.status_line() == 'convert mode'
    run(app, capsys, '5 ft to m', 'places 3')
    assert app.status_line() == 'convert mode  ·  last result 1.524 m  ·  places 3  ·  1 undo step'
    run(app, capsys, 'fuses', 'mini')
    assert app.status_line() == 'fuses mode  ·  mini fuses  ·  1 undo step'


# ----------------------------------------------------------------------------------------------
# #56: the live preview
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('line', 'expected'),
    [
        ('2 + 3', '= 5'),
        ('sqrt(2)', '= 1.414213562373095048801688724'),
        ('x = 2 + 3', '= 5'),  # the value, not assigned
        ('max(1, 2) ** 3!', '= 64'),
        ('math.floor(2.5)', '= 2'),
        ('bit(4) as hex', '= 0x10'),
        ('255 as hex', '= 0xFF'),
        ('[abs(-1), len("ab")]', '= [1, 2]'),
        ('sum([1, 2])', '= 3'),
        ('(1 + 2', '= 3'),  # brackets are closed, as when it's entered
    ],
)
def test_safe_lines_are_previewed(app: App, line: str, expected: str) -> None:
    assert app.preview(line) == expected


@pytest.mark.parametrize(
    'line',
    [
        'print(5)',
        'import random',
        'random.random()',
        '(y := 5)',
        'L.append(5)',
        'f(2)',  # your own lambdas
        'open("x")',
        '__import__("os")',
        'globals()',
        'vars',  # commands
        'prec 50',
        '1 +',  # incomplete
        '1/0',  # fails
        'nonsense',
        '',
    ],
)
def test_unsafe_or_incomplete_lines_arent(app: App, capsys: pytest.CaptureFixture[str], line: str) -> None:
    run(app, capsys, 'L = [1]', 'f = lambda n: n', 'import random')
    assert app.preview(line) is None


def test_preview_changes_nothing(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'x = 1', '10')
    before = dict(app.modes['calc'].engine.namespace)  # type: ignore[attr-defined]
    for line in ('x = 99', 'x += 1', '+= 5', 'y = 3', 'sqrt(4)', '2.5 * 2'):
        app.preview(line)
    engine = app.modes['calc'].engine  # type: ignore[attr-defined]
    assert engine.namespace == before
    assert engine.ans == 10
    assert app.undo_steps['calc'] != []  # (the two lines run)
    assert len(app.undo_steps['calc']) == 2


def test_preview_of_an_update(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'x = 10', '4')
    assert app.preview('x += 5') == '= 15'
    assert app.preview('*= 3') == '= 12'


def test_preview_with_a_shadowed_name(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'abs = print', 'sqrt = lambda n: n')
    assert app.preview('abs(-1)') is None
    assert app.preview('sqrt(4)') is None


def test_preview_off(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'preview off')
    assert app.preview('2 + 3') is None
    assert not app.settings.preview


def test_preview_in_other_modes(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'time')
    assert app.preview('7:30 + 4:51 + 8:56 + 9:01') == '= 30:18 (30.3 hours)'
    assert app.preview('9:30am to 5pm as fraction') == '= 7 1/2 hours'
    assert app.preview('cal') is None
    run(app, capsys, '1:00', 'sum', '2:00')
    assert app.preview('3:00') == 'Total: 5:00 (5 hours)'
    assert 'Total: 2:00' in run(app, capsys, '0:00')  # nothing was added by the preview
    run(app, capsys, 'convert')
    assert app.preview('5 ft to m') == '5 ft = 1.524 m'
    assert app.preview('to cm') is None  # no last result yet: the preview didn't make one
    run(app, capsys, 'fuses', 'mini')
    assert 'roughly' in (app.preview('10 50') or '')
    run(app, capsys, 'maxi')
    assert app.modes['fuses'].fuse_type == 'maxi'  # type: ignore[attr-defined]
    app.preview('mini 10 50')
    assert app.modes['fuses'].fuse_type == 'maxi'  # type: ignore[attr-defined]


def test_previewer_drops_stale_results() -> None:
    pytest.importorskip('prompt_toolkit')
    import threading

    from calc.terminal import Previewer

    release = threading.Event()
    seen: list[str] = []

    def compute(text: str) -> str:
        seen.append(text)
        if text == 'slow':
            release.wait(5)
        return text.upper()

    drawn = threading.Event()
    previewer = Previewer(compute, drawn.set, delay=0.0)
    previewer.request('slow')
    while not seen:
        threading.Event().wait(0.01)
    previewer.request('fast')  # typed while "slow" is still being worked out
    threading.Event().wait(0.05)
    assert previewer.current('fast') is None
    release.set()
    previewer.wait()
    assert previewer.current('fast') == 'FAST'
    assert previewer.current('slow') is None  # out of date: the line no longer says that
    assert drawn.is_set()
    assert seen == ['slow', 'fast']


# ----------------------------------------------------------------------------------------------
# #57: colouring
# ----------------------------------------------------------------------------------------------


def styled(app: App, text: str) -> list[tuple[str, str]]:
    """The fragments that have a style, without the "class:" prefix."""
    fragments = app.highlight(text)
    assert ''.join(piece for _, piece in fragments) == text  # nothing lost or added
    return [(style.removeprefix('class:'), piece) for style, piece in fragments if style]


def test_calc_colouring(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'rate = 5')
    assert styled(app, "rate * 0x1F + nope - sqrt(2.5k) + 'text'  # note") == [
        ('name', 'rate'),
        ('number', '0x1F'),
        ('unknown', 'nope'),
        ('number', '2.5k'),
        ('string', "'text'"),
        ('comment', '# note'),
    ]


def test_calc_colouring_of_brackets(app: App) -> None:
    assert styled(app, '(1 + 2))') == [('number', '1'), ('number', '2'), ('error', ')')]
    assert styled(app, '[1)') == [('number', '1'), ('error', ')')]
    assert styled(app, '(1 + 2') == [('number', '1'), ('number', '2')]  # closed for you, so fine


def test_calc_colouring_knows_names_the_line_makes(app: App) -> None:
    assert ('unknown', 'x') not in styled(app, 'x = 5')
    assert ('unknown', 'n') not in styled(app, 'f = lambda n: n * 2')
    assert ('unknown', 'i') not in styled(app, '[i * 2 for i in range(3)]')
    assert ('unknown', 'mod') not in styled(app, 'pow(2, 10, mod=3)')
    assert styled(app, 'if') == [('keyword', 'if')]


def test_command_words_are_coloured_as_commands(app: App) -> None:
    assert styled(app, 'prec 50') == [('command', 'prec')]
    assert styled(app, '  vars') == [('command', 'vars')]
    assert ('command', 'vars') not in styled(app, 'vars()')  # Python's vars()


def test_time_colouring(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'time')
    assert styled(app, '9:30am to 5pm + 1 hour 30 minutes on 5/16/26 blah') == [
        ('time', '9:30am'),
        ('keyword', 'to'),
        ('time', '5pm'),
        ('number', '1'),
        ('unit', 'hour'),
        ('number', '30'),
        ('unit', 'minutes'),
        ('keyword', 'on'),
        ('time', '5/16/26'),
        ('unknown', 'blah'),
    ]
    assert styled(app, '7.75 in h:mm') == [('number', '7.75'), ('keyword', 'in'), ('keyword', 'h:mm')]
    assert styled(app, 'cal May') == [('command', 'cal')]


def test_convert_colouring(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'convert')
    assert styled(app, '5 fl oz to mL') == [('number', '5'), ('unit', 'fl oz'), ('keyword', 'to'), ('unit', 'mL')]
    assert styled(app, '5 ft 9 inz to cm2') == [
        ('number', '5'),
        ('unit', 'ft'),
        ('number', '9'),
        ('unknown', 'inz'),
        ('keyword', 'to'),
        ('unit', 'cm2'),
    ]
    assert styled(app, '5\'9"') == [('number', '5'), ('unit', "'"), ('number', '9'), ('unit', '"')]


def test_fuses_colouring(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'fuses')
    assert styled(app, 'mini 10A 50mV') == [
        ('keyword', 'mini'),
        ('number', '10'),
        ('unit', 'A'),
        ('number', '50'),
        ('unit', 'mV'),
    ]
    assert styled(app, 'nano 10 5') == [('unknown', 'nano'), ('number', '10'), ('number', '5')]


def test_colouring_never_fails(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    for mode in ('calc', 'time', 'convert', 'fuses'):
        run(app, capsys, mode)
        for text in ('', ' ', '1,0', '"unclosed', '§', '((((', '5 to', '\t#'):
            styled(app, text)


# ----------------------------------------------------------------------------------------------
# #59: history search, and the prompt's two bottom lines
# ----------------------------------------------------------------------------------------------

UP = '\x1b[A'
ENTER = '\r'
CTRL_R = '\x12'


def type_keys(app: App, chunks: list[str], history: list[str], tmp_path: object) -> str:
    """What the prompt returns after `chunks` are typed, with `history` as the earlier lines."""
    pytest.importorskip('prompt_toolkit')
    import threading
    import time
    from pathlib import Path

    from prompt_toolkit.history import FileHistory
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput

    from calc.terminal import Hooks, PromptReader

    assert isinstance(tmp_path, Path)
    path = tmp_path / 'history.txt'
    stored = FileHistory(str(path))
    for line in history:
        stored.store_string(line)
    with create_pipe_input() as pipe:
        hooks = Hooks(status=app.status_line, preview=app.preview, highlight=app.highlight, preview_delay=0.01)
        reader = PromptReader(app.suggestions, path, hooks, console_input=pipe, console_output=DummyOutput())

        def feed() -> None:
            for chunk in chunks:
                time.sleep(0.2)
                pipe.send_text(chunk)

        threading.Thread(target=feed, daemon=True).start()
        return reader.read('>>> ')


HISTORY = ['9:30am + 1:00', '5 ft to m', '9:15 + 2:00', '2 + 2']


def test_up_searches_by_prefix(app: App, tmp_path: object) -> None:
    assert type_keys(app, ['9:', UP, ENTER], HISTORY, tmp_path) == '9:15 + 2:00'


def test_up_twice_goes_further_back(app: App, tmp_path: object) -> None:
    assert type_keys(app, ['9:', UP, UP, ENTER], HISTORY, tmp_path) == '9:30am + 1:00'


def test_up_with_nothing_typed_is_the_last_line(app: App, tmp_path: object) -> None:
    assert type_keys(app, [UP, ENTER], HISTORY, tmp_path) == '2 + 2'


def test_ctrl_r_searches_the_history(app: App, tmp_path: object) -> None:
    # the first Enter takes the line found, the second runs it
    assert type_keys(app, [CTRL_R, 'ft', ENTER, ENTER], HISTORY, tmp_path) == '5 ft to m'


def test_bottom_lines(app: App) -> None:
    pytest.importorskip('prompt_toolkit')
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput

    from calc.terminal import Hooks, PromptReader

    with create_pipe_input() as pipe:
        hooks = Hooks(status=app.status_line, preview=app.preview, highlight=app.highlight, preview_delay=0.0)
        reader = PromptReader(app.suggestions, None, hooks, console_input=pipe, console_output=DummyOutput())
        assert reader.previewer is not None
        reader.previewer.request('2 + 3')
        reader.previewer.wait()
        assert [fragment[1] for fragment in reader.toolbar_for('2 + 3')] == [' = 5', '\n', ' calc mode  ·  prec 28 ']
        reader.previewer.request('2 + 4')
        # until the new line is worked out, the old result isn't shown for it
        assert reader.toolbar_for('2 + 4')[0][1] in (' ', ' = 6')
        reader.previewer.wait()
        assert reader.toolbar_for('2 + 4')[0][1] == ' = 6'
        assert reader.toolbar_for('2 + 3')[0][1] == ' '  # stale


def test_preview_above_1000_digits_only_does_quick_lines(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    # a function or a fractional power can take seconds at that size, and would hold up typing
    run(app, capsys, 'prec 5000')
    assert (app.preview('1/3 * 3') or '').startswith('= 0.999')
    assert app.preview('(1/7)**3') is not None  # a whole power is quick
    assert app.preview('2**-3') == '= 0.125'
    assert app.preview('5!') == '= 120'
    assert app.preview('2**0.5') is None
    assert app.preview('sqrt(2)') is None
    assert app.preview('exp(1)') is None
    run(app, capsys, 'prec 1000')
    assert app.preview('sqrt(2)') is not None


def test_preview_works_out_constants_at_the_precision(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'prec 40')
    assert app.preview('pi') == '= 3.141592653589793238462643383279502884197'
    engine = app.modes['calc'].engine  # type: ignore[attr-defined]
    assert engine.library.math_names['pi'] != engine.preview('pi')  # the library wasn't changed
    assert app.preview('math.pi') is None  # that would need the library changed: until it's entered
    run(app, capsys, 'math.pi')
    assert app.preview('math.pi') == '= 3.141592653589793238462643383279502884197'
    run(app, capsys, 'pi = 3')
    assert app.preview('pi') == '= 3'
    run(app, capsys, 'prec 2000', 'del pi')
    assert app.preview('pi') is None  # 2,000 digits of pi isn't quick
