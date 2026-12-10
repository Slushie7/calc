"""Sum mode's stats: "sum stats on" shows the entries' count, mean, min and max."""

import pytest
from helpers import run

from calc.app import App
from calc.commands import Command, CommandTable, ParsedLine
from calc.settings import Setting, Settings


def first(out: str) -> str:
    return out.strip().splitlines()[0]


def test_sum_stats_is_off_by_default(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(app, capsys, 'sum stats').strip() == 'Sum stats is currently disabled'
    out = run(app, capsys, 'sum', '5', '-4')
    assert 'Count' not in out


def test_sum_stats_in_calc_mode(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(app, capsys, 'sum stats on').strip() == 'Sum stats is now enabled'
    assert app.settings.sum_stats
    run(app, capsys, 'sum', '5', '-4', '10.5')
    out = run(app, capsys, '3')
    assert out.splitlines()[:3] == [
        'Added 3 to the total',
        'Total: 14.5',
        'Count: 4  Mean: 3.625  Min: -4  Max: 10.5',
    ]
    assert app.mode.last_copy == '14.5'  # the clipboard still gets the total
    assert run(app, capsys, 'list').strip().endswith('Count: 4  Mean: 3.625  Min: -4  Max: 10.5')
    out = run(app, capsys, 'sum')
    assert out.strip().splitlines()[-1] == 'Count: 4  Mean: 3.625  Min: -4  Max: 10.5'  # with the final total
    assert run(app, capsys, 'sum stats').strip() == 'Sum stats is currently enabled'


def test_sum_stats_off(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'sum stats on', 'sum', '5')
    assert run(app, capsys, 'sum stats off').strip() == 'Sum stats is now disabled'
    assert 'Count' not in run(app, capsys, '6', 'list', 'sum')


def test_sum_stats_mean_is_at_the_precision(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'sum stats on', 'sum', '1', '1')
    assert 'Mean: 1.333333333333333333333333333' in run(app, capsys, '2')
    run(app, capsys, 'places 2')
    assert 'Mean: 1.33' in run(app, capsys, 'list')


def test_no_stats_without_entries(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    out = run(app, capsys, 'sum stats on', 'sum', 'sum')
    assert 'Count' not in out


def test_sum_stats_in_time_mode(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'sum stats on', 'time', 'sum', '7:41', '9:30am to 5pm')
    out = run(app, capsys, '-0:30')
    assert out.splitlines()[:3] == [
        'Subtracted 0:30 from the total',
        'Total: 14:41 (≈14.6833 hours)',
        'Count: 3  Mean: 4:53:40  Min: -0:30  Max: 7:41',
    ]
    assert app.mode.last_copy == '14:41'
    assert run(app, capsys, 'list').strip().endswith('Count: 3  Mean: 4:53:40  Min: -0:30  Max: 7:41')
    assert run(app, capsys, 'sum').strip().endswith('Count: 3  Mean: 4:53:40  Min: -0:30  Max: 7:41')


def test_sumstats_is_also_a_setting(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(app, capsys, 'sumstats on').strip() == 'Sum stats is now enabled'
    assert 'sumstats         on' in run(app, capsys, 'settings')
    assert run(app, capsys, 'sum stats reset').strip() == 'Sum stats is now disabled (the default)'


def test_sum_stats_errors(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert 'Expected "on" or "off", not "maybe"' in run(app, capsys, 'sum stats maybe')
    assert 'Expected "on" or "off"' in run(app, capsys, 'time sum stats maybe')


def test_sum_is_still_an_expression_in_calc_mode(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'sum', '5', 'sum')
    assert first(run(app, capsys, 'sum + 1')) == '6'
    assert first(run(app, capsys, 'sum -1')) == '4'
    assert first(run(app, capsys, 'sum * 2')) == '10'


def test_a_command_that_takes_only_some_arguments() -> None:
    table = CommandTable([Command(('sum',), '', lambda _argument: None, '[stats]', takes=lambda a: a == 'stats')])
    assert table.match(ParsedLine.parse('sum')) is not None
    assert table.match(ParsedLine.parse('sum stats')) is not None
    assert table.match(ParsedLine.parse('sum + 5')) is None
    assert table.match(ParsedLine.parse('sum foo')) is None


def test_sum_stats_is_saved(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    saved: list[Setting] = []
    app.mode.save_setting = saved.append
    run(app, capsys, 'sum stats on')
    assert [setting.name for setting in saved] == ['sumstats']
    run(app, capsys, 'sum stats')  # only showing it saves nothing
    assert len(saved) == 1


def test_settings_default() -> None:
    assert Settings().sum_stats is False
