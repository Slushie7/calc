"""undo (#22), and sum mode's list (#23)."""

from pathlib import Path

import pytest
from helpers import run

from calc.app import App
from calc.modes.calc import CalcMode
from calc.modes.calc.saves import SaveStore
from calc.persistence import SettingsStore
from calc.settings import Settings


def lines(out: str) -> list[str]:
    return [line for line in out.splitlines() if line]


def test_nothing_to_undo(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert lines(run(app, capsys, 'undo')) == ['There is nothing to undo']


def test_undo_results(app: App, capsys: pytest.CaptureFixture[str], clipboard: object) -> None:
    del clipboard
    run(app, capsys, '10', '20')
    assert lines(run(app, capsys, 'undo')) == ['Undid "20" (1 more step can be undone)']
    assert lines(run(app, capsys, 'ans')) == ['10']
    run(app, capsys, 'undo')  # the "ans" line
    assert lines(run(app, capsys, 'undo')) == ['Undid "10" (nothing more to undo)']
    assert app.modes['calc'].engine.ans is None  # type: ignore[attr-defined]
    assert app.mode.last_copy is None


def test_undo_restores_what_copy_copies(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, '10', '20', 'undo')
    assert app.mode.last_copy == '10'
    assert app.mode.last_output is not None
    assert app.mode.last_output.raw == '10'


def test_undo_variables(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'x = 1', 'x += 5', 'y = 2')
    run(app, capsys, 'undo')
    assert lines(run(app, capsys, 'vars')) == ['x = 6']
    run(app, capsys, 'undo')
    assert lines(run(app, capsys, 'vars')) == ['x = 1']


@pytest.mark.parametrize('command', ['reset', 'vars clear', 'del x y'])
def test_undo_bulk_changes(app: App, capsys: pytest.CaptureFixture[str], command: str) -> None:
    run(app, capsys, 'x = 1', 'y = 2', '42', command)
    run(app, capsys, 'undo')
    assert lines(run(app, capsys, 'vars')) == ['x = 1', 'y = 2']
    assert lines(run(app, capsys, 'ans')) == ['42']


def test_undo_load(app: App, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    mode = app.modes['calc']
    assert isinstance(mode, CalcMode)
    mode.saves = SaveStore(tmp_path)
    run(app, capsys, 'x = 1', 'save s', 'vars clear', 'y = 2', 'load s')
    assert lines(run(app, capsys, 'vars')) == ['y = 2', 'x = 1']
    run(app, capsys, 'undo')
    assert lines(run(app, capsys, 'vars')) == ['y = 2']


def test_undo_imports(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'import statistics', 'undo')
    assert 'NameError' in run(app, capsys, 'statistics')


def test_lines_that_change_nothing_arent_steps(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'x = 1', 'vars', 'help', 'prec 30', 'print(5)', '# a comment', '1/0', 'nonsense')
    assert lines(run(app, capsys, 'undo')) == ['Undid "x = 1" (nothing more to undo)']


def test_settings_arent_undone(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, '1', 'prec 50', 'undo')
    assert app.settings.precision == 50


def test_undo_after_changing_decimal_mode(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, '1', 'decimal off', '2', 'undo')
    assert lines(run(app, capsys, 'sqrt(2)')) == ['1.4142135623730951']  # float math, as the setting says
    run(app, capsys, 'decimal on')
    assert lines(run(app, capsys, 'sqrt(2)')) == ['1.414213562373095048801688724']


def test_each_mode_has_its_own_undo(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'x = 1', 'time', '9:30am + 1:00', 'calc', 'undo')
    assert lines(run(app, capsys, 'vars')) == ['There are no variables yet']
    run(app, capsys, 'time')
    assert lines(run(app, capsys, 'undo')) == ['Undid "9:30am + 1:00" (nothing more to undo)']
    assert 'There is no previous result' in run(app, capsys, '+= 1:00')


def test_undo_in_convert_mode(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'convert', '5 ft to m', '1 lb to kg', 'undo')
    assert lines(run(app, capsys, 'to cm')) == ['1.524 m = 152.4 cm']


def test_undo_in_fuses_mode(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'fuses', 'mini', 'maxi', 'undo')
    assert 'mini fuse' in run(app, capsys, '10 50')


def test_undo_limit(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert app.settings.undo == 50
    run(app, capsys, 'undolimit 2', '1', '2', '3', '4')
    assert len(app.undo_steps['calc']) == 2
    run(app, capsys, 'undo', 'undo')
    assert lines(run(app, capsys, 'undo')) == ['There is nothing to undo']
    assert lines(run(app, capsys, 'ans')) == ['2']


def test_undo_off(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, '1', '2', 'undolimit 0')
    assert app.undo_steps['calc'] == []
    run(app, capsys, '3')
    assert 'Undo is turned off' in run(app, capsys, 'undo')
    assert lines(run(app, capsys, 'ans')) == ['3']
    assert 'Error' in run(app, capsys, 'undolimit -1')
    assert 'Error' in run(app, capsys, 'undolimit 1001')


def test_undo_history_isnt_saved(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = SettingsStore(tmp_path / 'settings.json')
    first = App(Settings(), copier=lambda text: None, store=store)
    run(first, capsys, 'undolimit 7', '1', '2')
    second = App(Settings(), copier=lambda text: None, store=store)
    assert store.load(second.settings) == []
    assert second.settings.undo == 7  # the limit is a setting, and is saved
    assert lines(run(second, capsys, 'undo')) == ['There is nothing to undo']


def test_undo_is_a_command_word(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert lines(run(app, capsys, 'list(range(3))')) == ['[0, 1, 2]']
    # a variable can have a command's name since 2.5, but on its own the word still runs the command
    assert '"undo" is also a command' in run(app, capsys, 'undo = 1')
    assert 'Undid "undo = 1"' in run(app, capsys, 'undo')


# ----------------------------------------------------------------------------------------------
# Sum mode
# ----------------------------------------------------------------------------------------------


def test_sum_list_and_undo(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert 'There are no entries in the sum yet: enter "sum" to start a running total' in run(app, capsys, 'list')
    run(app, capsys, 'sum')
    assert lines(run(app, capsys, 'list')) == ['There are no entries in the sum yet']
    run(app, capsys, '5', '-3', '10.5')
    assert lines(run(app, capsys, 'list')) == [
        '    1.      5   total      5',
        '    2.     -3   total      2',
        '    3.   10.5   total   12.5',
    ]
    out = lines(run(app, capsys, 'undo'))
    assert out == ['Undid "10.5" (3 more steps can be undone)']
    assert 'Total: 2' in run(app, capsys, '0')
    assert len(lines(run(app, capsys, 'list'))) == 3


def test_sum_list_after_sum_mode_ends(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'sum', '1', '2', 'sum')
    assert len(lines(run(app, capsys, 'list'))) == 2  # the last sum's entries
    run(app, capsys, 'sum')
    assert 'no entries' in run(app, capsys, 'list')  # a new sum starts empty


def test_undo_turning_sum_mode_on(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'sum', '1', 'sum', 'undo')
    assert app.mode.prompt == 'sum >>> '
    assert 'Total: 3' in run(app, capsys, '2')
