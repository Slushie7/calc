"""What the completion menu offers, and the menu itself driven by simulated keystrokes."""

import threading
import time

import pytest

from calc.app import App
from calc.completion import Suggestion, current_word, matching
from calc.modes.calc import CalcMode
from calc.modes.convert.units import CATEGORIES
from calc.settings import Settings


@pytest.fixture
def app() -> App:
    return App(Settings(clipboard=False))


def texts(app: App, line: str, explicit: bool = False) -> list[str]:
    return [suggestion.text for suggestion in app.suggestions(line, explicit)]


def test_matching_is_a_case_insensitive_prefix_match() -> None:
    assert matching('B', [('bin', 'x'), ('hex', 'y'), ('BIN', 'z')]) == [
        Suggestion('bin', 1, 'x'),
        Suggestion('BIN', 1, 'z'),
    ]
    assert matching('', [('a', ''), ('a', '')]) == [Suggestion('a', 0, '')]  # duplicates dropped


def test_current_word() -> None:
    assert current_word('2 * math.sq') == 'math.sq'
    assert current_word('x + ') == ''
    assert current_word('5 m/', '_./') == 'm/'


# ----------------------------------------------------------------------------------------------
# Options pop up by themselves after a command word
# ----------------------------------------------------------------------------------------------


def test_setting_options(app: App) -> None:
    assert texts(app, 'format ') == ['default', 'bin', 'hex', 'eng', 'reset']
    assert texts(app, 'format h') == ['hex']
    assert texts(app, 'FORMAT ') == []  # commands are case-sensitive
    assert texts(app, 'commas ') == ['on', 'off', 'reset']
    assert texts(app, 'suffix ') == ['metric', 'financial', 'reset']
    assert texts(app, 'format hex ') == []  # only the first argument has options


def test_the_current_value_is_marked(app: App) -> None:
    metas = {s.text: s.meta for s in app.suggestions('format ', False)}
    assert metas['default'].endswith('(current)')
    assert not metas['hex'].endswith('(current)')
    app.settings.display_format = 'hex'
    app.settings.pad = 8
    assert {s.text: s.meta for s in app.suggestions('format ', False)}['hex'].endswith('(current)')


def test_command_options(app: App) -> None:
    assert texts(app, 'mode ') == ['calc', 'time', 'convert', 'fuses']
    assert texts(app, 'modes ') == ['calc', 'time', 'convert', 'fuses']
    assert texts(app, 'settings ') == ['reset']
    assert 'prec' in texts(app, 'help ') and 'fuses' in texts(app, 'help ')
    app.switch('convert')
    assert texts(app, 'units ') == [*CATEGORIES, 'all']  # 2.4 adds eight kinds (#42)


def test_nothing_pops_up_while_typing_an_expression(app: App) -> None:
    for line in ['', 's', 'sq', '2 + ', '2 + sq', 'sum ', 'x = ', 'prec ']:
        assert texts(app, line) == [], line


# ----------------------------------------------------------------------------------------------
# Tab completes names
# ----------------------------------------------------------------------------------------------


def test_tab_completes_commands_and_names(app: App) -> None:
    assert texts(app, 'pre', explicit=True) == ['prec', 'precision', 'preview', 'prev']
    assert 'sqrt' in texts(app, 'sq', explicit=True)
    assert 'sqrt' in texts(app, '2 * sq', explicit=True)
    assert texts(app, '2 * math.fact', explicit=True) == ['factorial']
    app.process('my_value = 5')
    assert 'my_value' in texts(app, 'my', explicit=True)
    meta = {s.text: s.meta for s in app.suggestions('my', True)}
    assert meta['my_value'] == '5'


def test_tab_offers_mode_specific_words(app: App) -> None:
    app.switch('fuses')
    assert 'mini' in texts(app, 'mi', explicit=True)
    assert 'mode' in texts(app, 'mo', explicit=True)
    assert 'sqrt' not in texts(app, 'sq', explicit=True)


def test_tab_never_evaluates_anything(app: App) -> None:
    app.process('calls = []')
    app.process('f = lambda: calls.append(1)')
    texts(app, 'f().', explicit=True)
    texts(app, 'f.', explicit=True)
    calc = app.modes['calc']
    assert isinstance(calc, CalcMode)
    assert calc.engine.namespace['calls'] == []


# ----------------------------------------------------------------------------------------------
# The real menu (prompt_toolkit), driven with keystrokes
# ----------------------------------------------------------------------------------------------

DOWN, UP, TAB, ENTER = '\x1b[B', '\x1b[A', '\t', '\r'


def type_keys(app: App, chunks: list[str]) -> str:
    """Send keys to a real prompt_toolkit session the way a person would: with pauses, since the menu
    is filled in the background."""
    prompt_toolkit = pytest.importorskip('prompt_toolkit')
    del prompt_toolkit
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput

    from calc.terminal import PromptReader

    with create_pipe_input() as pipe:
        reader = PromptReader(app.suggestions, None, console_input=pipe, console_output=DummyOutput())

        def feed() -> None:
            for chunk in chunks:
                time.sleep(0.25)
                pipe.send_text(chunk)

        threading.Thread(target=feed, daemon=True).start()
        return reader.read('>>> ')


@pytest.mark.parametrize(
    ('chunks', 'line'),
    [
        (['format ', DOWN, ENTER], 'format default'),
        (['format ', DOWN, DOWN, DOWN, ENTER], 'format hex'),
        (['format ', UP, ENTER], 'format reset'),
        (['format ', UP, UP, ENTER], 'format eng'),
        (['sq', TAB, ENTER], 'sqrt'),
    ],
)
def test_menu_with_keystrokes(app: App, chunks: list[str], line: str) -> None:
    assert type_keys(app, chunks) == line


def test_ctrl_d_leaves_but_ctrl_w_and_ctrl_z_edit(app: App) -> None:
    # (before 2.5, Ctrl+W and Ctrl+Z left the calculator at once; now they delete a word and undo typing)
    with pytest.raises(EOFError):
        type_keys(app, ['\x04'])
    assert type_keys(app, ['one two', '\x17', ENTER]) == 'one '
    assert type_keys(app, ['abc', '\x1a', ENTER]) == 'ab'  # (prompt_toolkit undoes a keystroke at a time)
