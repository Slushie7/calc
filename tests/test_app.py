"""The REPL layer: commands, settings, modes, clipboard and error reporting, in every mode."""

import time
from dataclasses import replace
from pathlib import Path

import pytest
from helpers import FakeClipboard, ScriptedReader, run

from calc.app import App
from calc.modes import MODES
from calc.modes.calc import CalcMode
from calc.modes.calc.engine import Evaluator
from calc.modes.calc.mode import ALL_EXAMPLES
from calc.modes.calc.numfmt import format_value
from calc.settings import SETTINGS, Settings
from calc.style import strip_ansi

MODE_NAMES = [mode.name for mode in MODES]


def in_mode(app: App, name: str, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, name)
    assert app.mode.name == name


# ----------------------------------------------------------------------------------------------
# Things that must work in every mode
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize('mode', MODE_NAMES)
def test_help_works_in_every_mode(app: App, capsys: pytest.CaptureFixture[str], mode: str) -> None:
    # "help" in fuses mode used to be an error ("You must select a fuse type")
    in_mode(app, mode, capsys)
    out = run(app, capsys, 'help all')  # (plain "help" is a one-screen overview since 2.5)
    assert 'General commands' in out
    assert 'Error' not in out
    for setting in SETTINGS:
        assert f'"{setting.name} ' in out
    assert 'Error' not in run(app, capsys, 'help')


@pytest.mark.parametrize('mode', MODE_NAMES)
def test_settings_commands_work_in_every_mode(app: App, capsys: pytest.CaptureFixture[str], mode: str) -> None:
    in_mode(app, mode, capsys)
    assert 'Debug mode is now enabled' in run(app, capsys, 'debug on')
    assert app.settings.debug
    assert 'Precision is currently 28 significant digits' in run(app, capsys, 'prec')
    assert 'Precision is now 50 significant digits' in run(app, capsys, 'precision 50')
    assert 'Error: Expected "on" or "off", not "maybe"' in run(app, capsys, 'clipboard maybe')


@pytest.mark.parametrize('mode', MODE_NAMES)
def test_clear_screen_works_in_every_mode(app: App, capsys: pytest.CaptureFixture[str], mode: str) -> None:
    in_mode(app, mode, capsys)
    capsys.readouterr()
    app.process('cls')
    out = capsys.readouterr().out
    assert out == '\x1b[2J\x1b[3J\x1b[H'  # ANSI codes rather than a "cls" shell; and no blank line after


@pytest.mark.parametrize(
    ('mode', 'line', 'copied'),
    [('calc', '2+3', '5'), ('fuses', 'mini 10 5', '672.9 mA'), ('convert', '1 ft to in', '12')],
)
def test_results_are_copied_in_every_mode(
    app: App, clipboard: FakeClipboard, capsys: pytest.CaptureFixture[str], mode: str, line: str, copied: str
) -> None:
    in_mode(app, mode, capsys)
    run(app, capsys, line)
    assert clipboard.copies == [copied]
    # Ctrl+C at the prompt (and "copy") copies the current mode's last result, announcing it
    capsys.readouterr()
    app.copy_last()
    assert f'Copied {copied} to the clipboard' in strip_ansi(capsys.readouterr().out)
    assert 'Copied' in run(app, capsys, 'copy')
    assert clipboard.copies == [copied] * 3


def test_ctrl_c_copies_the_current_modes_result(
    app: App, clipboard: FakeClipboard, capsys: pytest.CaptureFixture[str]
) -> None:
    # Ctrl+C used to copy calc's ans as it was when the program started: always "None"
    run(app, capsys, 'clipboard off', '6*7', 'fuses')
    app.copy_last()
    assert 'Nothing to copy yet' in capsys.readouterr().out
    run(app, capsys, 'calc')
    app.copy_last()
    assert clipboard.copies == ['42']


def test_copy_uses_the_display_format(app: App, clipboard: FakeClipboard, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'format hex', '255', 'format default', 'commas on', '1234567')
    assert clipboard.copies == ['0xFF', '1,234,567']


def test_clipboard_failure_is_reported_but_the_result_still_shows(
    app: App, clipboard: FakeClipboard, capsys: pytest.CaptureFixture[str]
) -> None:
    clipboard.fail = True
    out = run(app, capsys, '2+2')
    assert out.splitlines()[:2] == ['4', '(could not copy to the clipboard)']


def test_nothing_is_copied_with_clipboard_off(
    app: App, clipboard: FakeClipboard, capsys: pytest.CaptureFixture[str]
) -> None:
    run(app, capsys, 'clipboard off', '1+1')
    assert clipboard.copies == []


# ----------------------------------------------------------------------------------------------
# Commands versus expressions
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('line', 'expected'),
    [
        ('sum + 5', '5'),  # an expression using the running total, not the "sum" command
        ("format(255, 'x')", 'ff'),  # the builtin, not the "format" setting
        # a command word can be a variable since 2.5, with a note that on its own it still runs the command
        ('format = 3', '"format" is also a command'),
        ('copy = 3', '"copy" is also a command'),
        ('x = format', 'Set x to <function'),  # the name can still be read
        ('help me', 'No help on "me"'),
        ('prec -5', 'Precision must be between'),  # still the setting, with a clear complaint
    ],
)
def test_command_words_inside_expressions(
    app: App, capsys: pytest.CaptureFixture[str], line: str, expected: str
) -> None:
    assert expected in run(app, capsys, line)


def test_commands_are_case_sensitive(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    # like Python's names: "Decimal" is the class, not the decimal setting
    assert "<class 'decimal.Decimal'>" in run(app, capsys, 'Decimal')
    out = run(app, capsys, 'COMMAS On')
    assert 'SyntaxError' in out and '(commands are lowercase: "commas")' in out
    assert '(commands are lowercase: "help")' in run(app, capsys, 'HELP')
    assert 'lowercase' not in run(app, capsys, 'Foo')  # not a command at all
    assert not app.settings.commas


@pytest.mark.parametrize('word', ['exit', 'quit', 'break', '\x17'])
def test_exit(app: App, capsys: pytest.CaptureFixture[str], word: str) -> None:
    run(app, capsys, word)
    assert not app.running


def test_command_names_are_unique() -> None:
    App(Settings(clipboard=False))  # raises if two commands claim the same word


# ----------------------------------------------------------------------------------------------
# Modes
# ----------------------------------------------------------------------------------------------


def test_sum_mode_copies_the_running_total(
    app: App, clipboard: FakeClipboard, capsys: pytest.CaptureFixture[str]
) -> None:
    run(app, capsys, 'sum', '5', '3.5', '-2', '"text"', 'sum')
    assert clipboard.copies == ['5', '8.5', '6.5', 'text']
    app.copy_last()  # Ctrl+C after sum mode ends copies the final sum
    assert clipboard.copies[-1] == '6.5'


def test_float_fallback_is_announced(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    out = run(app, capsys, 'import random', 'random.random() * 0')
    assert "Decimal arithmetic couldn't do part of this, so floats were used there" in out
    assert 'about 16 significant digits' in out
    assert 'TypeError' not in out  # the reason is only shown in debug mode
    assert 'TypeError' in run(app, capsys, 'debug on', 'random.random() * 0')


def test_switching_modes(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    out = run(app, capsys, 'fuses')
    assert 'Fuse Current Calculator (fuses mode)' in out
    assert 'Settings: clipboard on, debug off' in out
    assert app.mode.name == 'fuses'
    assert 'Already in fuses mode' in run(app, capsys, 'mode fuses')
    run(app, capsys, 'mode calc')
    assert app.mode.name == 'calc'
    assert 'Unknown mode "nope"' in run(app, capsys, 'mode nope')


def test_mode_lists_the_modes(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    out = run(app, capsys, 'mode')
    assert 'Mode is currently calc' in out
    for name in MODE_NAMES:
        assert f'"{name}"' in out


def test_modes_keep_their_state(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'x = 5', 'fuses', 'mini', 'calc')
    assert '10' in run(app, capsys, 'x * 2')
    run(app, capsys, 'fuses')
    assert 'roughly' in run(app, capsys, '10 5')  # still mini


def test_prompts_show_state(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert app.mode.prompt == '>>> '
    run(app, capsys, 'sum')
    assert app.mode.prompt == 'sum >>> '
    run(app, capsys, 'fuses')
    assert app.mode.prompt == 'fuses >>> '
    run(app, capsys, 'micro')
    assert app.mode.prompt == 'fuses:micro2 >>> '
    run(app, capsys, 'convert')
    assert app.mode.prompt == 'convert >>> '


# ----------------------------------------------------------------------------------------------
# Output
# ----------------------------------------------------------------------------------------------


def test_errors_are_one_line_unless_debugging(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(app, capsys, '1/0').splitlines()[0] == 'ZeroDivisionError: division by zero'
    assert run(app, capsys, '(1+').splitlines()[0] == 'SyntaxError: invalid syntax'
    assert 'Traceback' in run(app, capsys, 'debug on', '1/0')


def test_unexpected_errors_always_show_a_traceback(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert 'Traceback' in run(app, capsys, 'iter([]).__next__()')  # StopIteration isn't an expected error


def test_every_line_is_followed_by_a_blank_line(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(app, capsys, '1+1', 'debug off', '1/0') == (
        '2\n\nDebug mode is now disabled\n\nZeroDivisionError: division by zero\n\n'
    )


def test_sum_mode_messages(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    out = run(app, capsys, 'sum', '5 - 3', '-4', 'sum')
    assert out.split('\n\n')[:4] == [
        'Sum mode is now enabled: each number you enter is added to the total\nTotal: 0',
        'Added 2 to the total\nTotal: 2',
        'Subtracted 4 from the total\nTotal: -2',
        'Sum mode is now disabled\nFinal total: -2',
    ]


def test_import_messages(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    out = run(app, capsys, 'import statistics, base64 as b64', 'from fractions import Fraction', 'import math')
    assert 'Imported statistics\nImported base64 as b64' in out
    assert 'Imported Fraction from fractions' in out
    assert 'Imported math (the Decimal-aware version)' in out


def test_settings_list(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    out = run(app, capsys, 'settings')
    for setting in SETTINGS:
        assert setting.name in out
    assert 'General settings' in out and 'Calc mode settings' in out


@pytest.mark.parametrize('topic', ['prec', 'precision', 'sum', 'fuses', 'copy', 'reset'])
def test_help_topics(app: App, capsys: pytest.CaptureFixture[str], topic: str) -> None:
    out = run(app, capsys, f'help {topic}')
    assert out.strip()
    assert 'Error' not in out


# ----------------------------------------------------------------------------------------------
# The help text's examples are true
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize('example', ALL_EXAMPLES, ids=[e.source for e in ALL_EXAMPLES])
def test_help_examples(example: object) -> None:
    from calc.modes.calc.mode import Example

    assert isinstance(example, Example)
    settings = replace(Settings(clipboard=False), **example.settings)
    engine = Evaluator(settings)
    for line in example.setup:
        engine.evaluate(line)
    outcome = engine.evaluate(example.source)
    assert outcome is not None and not isinstance(outcome, list)
    assert format_value(outcome.value, settings) == example.result


def test_calc_help_mentions_every_calc_command() -> None:
    mode = CalcMode(Settings())
    text = '\n'.join(mode.help_lines())
    for command in mode.commands():
        assert f'"{command.name}"' in text


def test_general_help_explains_the_keys(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    for line in ('help keys', 'help all'):
        out = run(app, capsys, line)
        assert 'Up / Down' in out and 'Tab' in out and 'Ctrl+C' in out
    assert '"help keys"' in run(app, capsys, 'help')


def test_settings_reset(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'prec 50', 'format hex 8', 'commas on')
    out = run(app, capsys, 'settings reset', 'y')  # (it asks first since 2.5)
    assert 'Every setting is now back to its default' in out
    assert app.settings == Settings()
    assert 'Unknown option "nope"' in run(app, capsys, 'settings nope')


def test_settings_reset_keeps_modes_in_sync(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'prec 10', 'settings reset', 'y')
    for mode in app.modes.values():
        assert mode.settings is app.settings  # reset changes the shared object, not a copy
    assert '1.414213562373095048801688724' in run(app, capsys, 'sqrt(2)')


def test_run_loop(app: App, clipboard: FakeClipboard, capsys: pytest.CaptureFixture[str]) -> None:
    app.run(ScriptedReader('2+2', KeyboardInterrupt(), 'exit'), startup_warnings=['a warning'])
    out = strip_ansi(capsys.readouterr().out)
    assert 'Scientific Calculator' in out and 'a warning' in out
    assert 'Copied 4 to the clipboard' in out  # Ctrl+C at the prompt


def test_run_loop_ends_on_eof(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    app.run(ScriptedReader('1', EOFError()))
    assert app.running  # left the loop without "exit"


def test_a_failing_prompt_falls_back_to_plain_input(
    app: App, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    lines = iter(['3*3', 'exit'])
    monkeypatch.setattr('builtins.input', lambda prompt: next(lines))
    app.run(ScriptedReader(OSError('no console')))
    out = strip_ansi(capsys.readouterr().out)
    assert 'the enhanced prompt failed, so using a plain one' in out
    assert '\n9\n' in out


def test_make_reader_uses_input_when_not_a_console(app: App) -> None:
    from calc.app import PlainReader

    assert isinstance(app.make_reader(), PlainReader)  # pytest's stdin isn't a console


def test_lines_with_no_output_print_no_blank_line(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(app, capsys, '# a comment', 'print("hi")', '1') == 'hi\n1\n\n'


# ----------------------------------------------------------------------------------------------
# Found in the 2.1 code audit
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize('lines', [('z = [1]', 'z.append(z)', 'f = lambda n: f(n - 1)', 'f(1)')])
def test_runaway_recursion_is_a_one_line_error(
    app: App, capsys: pytest.CaptureFixture[str], lines: tuple[str, ...]
) -> None:
    out = run(app, capsys, *lines)
    assert 'RecursionError' in out and 'Traceback' not in out
    assert run(app, capsys, 'z') == '[1, [...]]\n\n'  # and a list containing itself displays as repr would


def test_run_tests_explains_when_the_tests_arent_there(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from calc import app as app_module

    # as if installed: the source file sits in site-packages, with no tests folder nearby
    monkeypatch.setattr(app_module, '__file__', str(tmp_path / 'site-packages' / 'calc' / 'app.py'))
    assert app_module.main(['--test']) == 1
    assert 'only available in a copy of the source code' in capsys.readouterr().out


def test_tab_descriptions_do_little_work(app: App) -> None:
    from calc.modes.calc.mode import _describe

    app.modes['calc'].engine.namespace['big'] = list(range(3_000_000))  # type: ignore[attr-defined]
    start = time.perf_counter()
    assert {s.text: s.meta for s in app.suggestions('bi', True)}['big'] == 'list[3000000]'
    assert time.perf_counter() - start < 0.1  # used to build the repr of every item
    assert _describe(2**1000) == 'int, about 301 digits'
    assert _describe('x' * 100) == "'xxxxxxxxxxxxxxxxxxxx..."


def test_tab_doesnt_run_a_custom_dir(app: App) -> None:
    class Sneaky:
        visible = 1

        def __dir__(self) -> list[str]:
            raise AssertionError('dir() was called')

    app.modes['calc'].engine.namespace['sneaky'] = Sneaky()  # type: ignore[attr-defined]
    assert [s.text for s in app.suggestions('sneaky.vi', True)] == ['visible']
