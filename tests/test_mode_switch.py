"""Switching modes and running a line there at once: "convert 600C to F", "time 9am to 5pm to minutes"."""

import datetime as dt

import pytest
from helpers import run

from calc.app import App
from calc.modes.time import TimeMode

NOW = dt.datetime(2026, 11, 27, 12, 25, 0)


def lines(out: str) -> list[str]:
    return [line for line in out.splitlines() if line]


@pytest.fixture(autouse=True)
def _fixed_now(app: App) -> None:
    mode = app.modes['time']
    assert isinstance(mode, TimeMode)
    mode.engine.now = lambda: NOW


@pytest.mark.parametrize(
    ('start', 'line', 'mode', 'shown'),
    [
        ('calc', 'convert 600C to F', 'convert', ['Unit Converter (convert mode)', '600 °C = 1112 °F']),
        ('convert', 'time 9am to 5pm to minutes', 'time', ['Time and Date Calculator (time mode)', '480 minutes']),
        ('time', 'calc 2 + 3', 'calc', ['Scientific Calculator (calc mode)', '5']),
        ('calc', 'conv 5 km to m', 'convert', ['Unit Converter (convert mode)', '5 km = 5000 m']),
        ('convert', 'mode calc 2 ** 10', 'calc', ['Scientific Calculator (calc mode)', '1024']),
        ('calc', 'mode conv 1 mi to km', 'convert', ['Unit Converter (convert mode)', '1 mi = 1.609344 km']),
        ('fuses', 'time 1:30 + 45 minutes', 'time', ['Time and Date Calculator (time mode)', '2:15 (2.25 hours)']),
    ],
)
def test_switch_and_run(
    app: App, capsys: pytest.CaptureFixture[str], start: str, line: str, mode: str, shown: list[str]
) -> None:
    """The mode's title (not its whole intro), then the line's result there; and calc stays in that mode."""
    app.mode = app.modes[start]
    assert lines(run(app, capsys, line))[: len(shown)] == shown
    assert app.mode.name == mode


def test_switch_to_fuses_and_run(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    out = lines(run(app, capsys, 'fuses mini 10 50'))
    assert out[0] == 'Fuse Current Calculator (fuses mode)'
    assert out[-1] == 'Current drawn by a  10 A  mini fuse dropping 50 mV is roughly 6.0 A'
    assert app.mode.name == 'fuses'


def test_already_in_the_mode_just_runs_the_line(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'convert')
    assert lines(run(app, capsys, 'convert 1 ft to in')) == ['1 ft = 12 in']
    assert lines(run(app, capsys, 'calc 1 + 1', 'calc 2 + 2')) == ['Scientific Calculator (calc mode)', '2', '4']


def test_the_mode_on_its_own_still_shows_the_intro(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    out = run(app, capsys, 'convert')
    assert 'Settings:' in out and app.prefill == ''
    run(app, capsys, 'calc 5 * 5', 'convert')
    assert app.prefill == '25 '  # the last result is carried to the prompt, as before
    run(app, capsys, 'calc')
    assert 'Unit Converter' in run(app, capsys, 'convert  ')  # (spaces after the word are nothing to run)
    assert app.prefill == '25 '


def test_no_number_is_carried_when_a_line_runs(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, '42', 'convert 1 m to cm')
    assert app.prefill == ''


def test_each_mode_keeps_its_own_results(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, '7 * 6', 'convert 1 km to m', 'calc ans + 0')
    assert lines(run(app, capsys, 'ans'))[-1] == '42'  # calc's ans, not convert's 1000


def test_undo_takes_back_the_whole_line(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """One step, in the mode the line ran in, called by the line as typed; the switch itself isn't undone."""
    run(app, capsys, 'x = 1', 'convert 600C to F', 'convert 1 ft to in')
    assert 'Undid "convert 1 ft to in" (1 more step can be undone)' in run(app, capsys, 'undo')
    assert 'Undid "convert 600C to F" (nothing more to undo)' in run(app, capsys, 'undo')
    assert app.mode.name == 'convert'
    run(app, capsys, 'calc x = 2')
    assert 'Undid "calc x = 2" (1 more step can be undone)' in run(app, capsys, 'undo')
    assert lines(run(app, capsys, 'vars')) == ['x = 1']


def test_an_error_is_reported_in_the_new_mode(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    out = lines(run(app, capsys, 'convert nonsense'))
    assert out == ['Unit Converter (convert mode)', 'Error: Expected <number> <unit> to <unit>, e.g. "5 km to mi"']
    assert app.mode.name == 'convert'  # the switch was asked for, so it stands


def test_unknown_mode(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    out = run(app, capsys, 'mode bogus 1 + 2')
    assert 'Unknown mode "bogus"' in out and app.mode.name == 'calc'


def test_a_variable_with_a_modes_name(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """ "time + 1" uses a variable called time; "time 1:00 in minutes" still switches."""
    run(app, capsys, 'time = 5')
    assert lines(run(app, capsys, 'time + 1', 'time * 2')) == ['6', '10']
    assert app.mode.name == 'calc'
    assert lines(run(app, capsys, 'time 1:00 in minutes'))[1] == '60 minutes'
    assert app.mode.name == 'time'


def test_commands_of_the_target_mode(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """The line run there can be one of that mode's commands."""
    out = lines(run(app, capsys, 'time cal 2/2026'))
    assert out[0] == 'Time and Date Calculator (time mode)' and 'February 2026' in out[1]
    assert 'Fuse type is now micro2' in run(app, capsys, 'fuses micro2')  # (fuses mode's way to choose a type)


def test_settings_and_general_commands_after_a_mode(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert 'Decimal places is now at most 2 decimals' in run(app, capsys, 'convert places 2')
    assert app.settings.places == 2 and app.mode.name == 'convert'


def test_pasted_lines_run_on_in_the_new_mode(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    out = lines(run(app, capsys, 'convert 5 km to m\n10 m to cm'))
    assert out[-1] == '10 m = 1000 cm'


def test_the_preview_works_it_out_in_that_mode(app: App) -> None:
    assert app.preview('convert 600C to F') == '600 °C = 1112 °F'  # (as convert mode previews "600C to F")
    assert app.preview('mode conv 1 ft to in') == '1 ft = 12 in'
    assert app.preview('time 9am to 5pm to minutes') == '= 480 minutes'
    assert app.mode.name == 'calc'  # nothing changed
    assert app.preview('convert') is None
    assert app.preview('convert places 2') is None  # a command: never previewed


def test_highlighting_colours_the_rest_as_that_mode_reads_it(app: App) -> None:
    assert app.highlight('convert 5 km to mi') == [
        ('class:command', 'convert'),
        ('', ' '),
        ('class:number', '5'),
        ('', ' '),
        ('class:unit', 'km'),
        ('', ' '),
        ('class:keyword', 'to'),
        ('', ' '),
        ('class:unit', 'mi'),
    ]
    assert app.highlight('mode time 9am')[-1] == ('class:time', '9am')
    assert app.highlight('mode conv') == [('class:command', 'mode'), ('', ' conv')]


@pytest.mark.parametrize('text', ['convert 5 km to ', 'conv 5 km to ', 'mode convert 5 km to ', 'mode conv 5 km to '])
def test_completion_is_that_modes(app: App, text: str) -> None:
    assert [s.text for s in app.suggestions(text, explicit=True)][:3] == ['m', 'cm', 'mm']


def test_completion_of_the_mode_name_itself(app: App) -> None:
    assert [s.text for s in app.suggestions('mode co', explicit=True)] == ['convert']
    assert 'convert' in [s.text for s in app.suggestions('conv', explicit=True)]


def test_help_mentions_it(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert '"<mode> [line]"   switch modes (calc, time, convert, fuses), and run a line there' in run(
        app, capsys, 'help'
    )
    out = run(app, capsys, 'help general')
    assert '"convert [line]"' in out and '"mode [name [line]]"' in out
