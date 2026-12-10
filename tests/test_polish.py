"""The polish changes after 2.4.1: the intro, mode aliases, "places N [fixed]" and resetting settings."""

from dataclasses import fields
from pathlib import Path

import pytest
from helpers import FakeClipboard, run

from calc.app import App
from calc.persistence import SettingsStore
from calc.settings import SETTINGS, Setting, Settings


def lines(out: str) -> list[str]:
    return [line for line in out.splitlines() if line]


def intro_settings(out: str) -> list[str]:
    line = next(line for line in out.splitlines() if line.startswith('Settings: '))
    return [item.split()[0] for item in line.removeprefix('Settings: ').split(', ')]


# ----------------------------------------------------------------------------------------------
# The intro
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize('mode', ['time', 'convert', 'fuses', 'calc'])
def test_the_intro_lists_settings_alphabetically(app: App, capsys: pytest.CaptureFixture[str], mode: str) -> None:
    if mode == 'calc':
        run(app, capsys, 'time')
    names = intro_settings(run(app, capsys, mode))
    assert names == sorted(names)
    assert {'clipboard', 'places', 'undolimit'} <= set(names)


def test_the_intro_has_calc_settings_only_in_calc_mode(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    convert = intro_settings(run(app, capsys, 'convert'))
    assert 'format' not in convert and 'suffix' not in convert and 'decimal' not in convert
    assert 'prec' in convert and 'commas' in convert  # they shape convert mode's results too (since 2.5)
    assert 'prec' in intro_settings(run(app, capsys, 'calc'))


@pytest.mark.parametrize('mode', ['time', 'convert', 'fuses', 'calc'])
def test_the_intro_mentions_help_once(app: App, capsys: pytest.CaptureFixture[str], mode: str) -> None:
    if mode == 'calc':
        run(app, capsys, 'time')
    assert run(app, capsys, mode).count('"help"') == 1


# ----------------------------------------------------------------------------------------------
# "modes" and "conv"
# ----------------------------------------------------------------------------------------------


def test_modes_lists_the_modes_like_mode(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(app, capsys, 'modes') == run(app, capsys, 'mode')
    assert 'Mode is currently calc' in run(app, capsys, 'modes')


@pytest.mark.parametrize('line', ['conv', 'mode conv', 'mode CONV', 'modes conv'])
def test_conv_switches_to_convert_mode(app: App, capsys: pytest.CaptureFixture[str], line: str) -> None:
    assert 'Unit Converter (convert mode)' in run(app, capsys, line)
    assert app.mode.name == 'convert'


def test_help_on_an_alias(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(app, capsys, 'help conv') == run(app, capsys, 'help convert')


def test_the_mode_list_shows_aliases(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert '(also "conv")' in run(app, capsys, 'mode')


def test_conv_is_completed_and_described(app: App) -> None:
    suggestions = {s.text: s.meta for s in app.suggestions('con', True)}
    assert 'conv' in suggestions


# ----------------------------------------------------------------------------------------------
# places N [fixed]
# ----------------------------------------------------------------------------------------------


def test_places_fixed_is_saved_and_loaded(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / 'settings.json')
    store.save(Settings(places=2, places_fixed=True))
    loaded = Settings()
    assert store.load(loaded) == []
    assert (loaded.places, loaded.places_fixed) == (2, True)
    store.save(Settings(places=3))
    loaded = Settings(places_fixed=True)
    store.load(loaded)
    assert (loaded.places, loaded.places_fixed) == (3, False)


def test_the_status_bar_says_fixed(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'places 2')
    assert 'places 2' in app.status_line() and 'fixed' not in app.status_line()
    run(app, capsys, 'places 2 fixed')
    assert 'places 2 fixed' in app.status_line()


def test_the_places_menu_marks_the_current_choice(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'places 2 fixed')
    current = [s.text for s in app.suggestions('places ', False) if s.meta.endswith('(current)')]
    assert current == ['2 fixed']
    run(app, capsys, 'places 2')
    current = [s.text for s in app.suggestions('places ', False) if s.meta.endswith('(current)')]
    assert current == ['2']


def test_places_with_eng_format(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'format eng', 'places 2')
    assert run(app, capsys, '4700').splitlines()[0] == '4.7k'
    run(app, capsys, 'places 2 fixed')
    assert run(app, capsys, '4700').splitlines()[0] == '4.70k'


def test_help_on_places_describes_fixed(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    out = run(app, capsys, 'help places')
    assert 'places <digits> [fixed]|off' in out and '2 fixed' in out


# ----------------------------------------------------------------------------------------------
# Resetting settings
# ----------------------------------------------------------------------------------------------


def test_settings_reset_doesnt_list_every_setting(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'prec 50')
    asked = [line for line in run(app, capsys, 'settings reset').splitlines() if line]  # (asks since 2.5)
    assert asked[0] == 'Put every setting back to its default? These would change: prec 50'
    out = [line for line in run(app, capsys, 'y').splitlines() if line]
    assert out == ['Every setting is now back to its default (they were: prec 50)']
    assert app.settings == Settings(clipboard=app.settings.clipboard)  # (the test app's clipboard is off)


@pytest.mark.parametrize('setting', SETTINGS, ids=lambda setting: setting.name)
def test_every_setting_resets_on_its_own(app: App, capsys: pytest.CaptureFixture[str], setting: Setting) -> None:
    changed = {
        'clipboard': 'on',
        'debug': 'on',
        'commas': 'on',
        'decimal': 'off',
        'prec': '50',
        'format': 'hex 8',
        'suffix': 'financial',
        'places': '2 fixed',
        'width': '32',
        'undolimit': '5',
        'preview': 'off',
        'clock': '24',
        'autosave': 'on',
        'sumstats': 'on',
    }
    found = setting
    run(app, capsys, f'{found.name} {changed[found.name]}', 'prec 40' if found.name != 'prec' else 'commas on')
    before = Settings(**{f.name: getattr(app.settings, f.name) for f in fields(Settings)})
    out = run(app, capsys, f'{found.name} reset')
    assert out.startswith(f'{found.label} is now ') and '(the default)' in out
    defaults = Settings()
    for field in fields(Settings):
        if field.name in (found.fields or (found.name,)):
            assert getattr(app.settings, field.name) == getattr(defaults, field.name), field.name
        elif field.name != 'clipboard':
            assert getattr(app.settings, field.name) == getattr(before, field.name), field.name  # nothing else


def test_every_settings_field_is_reset_by_some_setting() -> None:
    covered = {field for setting in SETTINGS for field in (setting.fields or (setting.name,))}
    assert covered == {field.name for field in fields(Settings)}


def test_a_setting_reset_is_saved(app: App, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    app.store = SettingsStore(tmp_path / 'settings.json')
    run(app, capsys, 'prec 50')
    loaded = Settings()
    app.store.load(loaded)
    assert loaded.precision == 50
    run(app, capsys, 'prec reset')
    loaded = Settings()
    app.store.load(loaded)
    assert loaded.precision == 28


def test_reset_is_offered_in_setting_menus(app: App) -> None:
    menu = {s.text: s.meta for s in app.suggestions('places ', False)}
    assert menu['reset'] == 'back to the default (off)'
    assert [s.text for s in app.suggestions('prec ', False)] == []  # no menu pops up for numbers


# ----------------------------------------------------------------------------------------------
# The 14 polish findings (2.5), one test or group each
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize('line', ['nope', '1/0', 'x +', 'info'])
def test_1_a_failing_line_is_never_an_undo_step(app: App, capsys: pytest.CaptureFixture[str], line: str) -> None:
    run(app, capsys, line)
    assert app.undo_steps['calc'] == []
    run(app, capsys, 'x = 1', 'undo', line)  # (eval() used to add __builtins__ after a restore)
    assert app.undo_steps['calc'] == []


def test_2_the_time_intro_lists_clock(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    names = intro_settings(run(app, capsys, 'time'))
    assert 'clock' in names and names == sorted(names)


def test_2_the_time_intro_says_sum_mode_is_on(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'time', 'sum', '1:30', 'calc')
    out = run(app, capsys, 'time')
    assert 'Sum mode is currently enabled' in out and 'Total: 1:30 (1.5 hours)' in out


@pytest.mark.parametrize(
    ('mode', 'line', 'hint'),
    [
        ('calc', 'cal', '("cal" is a command in time mode, so enter "time" first)'),
        ('calc', 'info 5/16', '("info" is a command in time mode, so enter "time" first)'),
        ('calc', 'kinds', '("kinds" is a command in convert mode, so enter "convert" first)'),
        ('convert', 'sum', '("sum" is a command in calc mode and time mode, so enter "calc" or "time" first)'),
        ('time', 'vars', '("vars" is a command in calc mode, so enter "calc" first)'),
        ('fuses', 'list', '("list" is a command in calc mode and time mode'),
    ],
)
def test_3_another_modes_command_says_where_it_works(
    app: App, capsys: pytest.CaptureFixture[str], mode: str, line: str, hint: str
) -> None:
    run(app, capsys, mode)
    assert hint in run(app, capsys, line)


def test_3_no_hint_for_a_variable_with_that_name(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert 'is a command in' not in run(app, capsys, 'cal = 4', 'cal + 1', 'cal + "a"')


def test_4_help_on_another_modes_command(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert '(only in time mode)' in run(app, capsys, 'help info')
    # each mode's own "sum", since they differ (2.5: it used to show only calc mode's)
    out = run(app, capsys, 'convert', 'help sum')
    assert 'a running total of results' in out and '(only in calc mode)' in out
    assert 'a running total of durations' in out and '(only in time mode)' in out
    assert 'only in' not in run(app, capsys, 'help kinds')  # (in convert mode now)


def test_5_settings_are_listed_alphabetically(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    out = run(app, capsys, 'settings')
    groups = [section.splitlines()[1:] for section in out.split('\n\n')[:3]]
    for rows in groups:
        names = [row.split()[0] for row in rows]
        assert names == sorted(names)
    help_rows = run(app, capsys, 'help settings').split('Settings (in every mode')[1].split('Any setting')[0]
    names = [row.split()[0].strip('"') for row in help_rows.splitlines()[1:] if row.strip()]
    assert names == sorted(names)


@pytest.mark.parametrize(
    ('line', 'expected'),
    [
        ('1/0', 'ZeroDivisionError: division by zero'),
        ('0/0', 'ZeroDivisionError: zero divided by zero is undefined'),
        ('1 // 0', 'ZeroDivisionError: division by zero'),
        ('exp(1e999999)', 'OverflowError: the result is too large to represent'),
        ('sqrt(-1)', "ValueError: sqrt() needs a number that isn't negative, not -1"),
        ('sqrt(-2.5)', "ValueError: sqrt() needs a number that isn't negative, not -2.5"),
        ('acos(2)', 'ValueError: acos() needs a number from -1 to 1, not 2'),
        ('math.acosh(0)', 'ValueError: acosh() needs a number of 1 or more, not 0'),
        ('log(0)', 'ValueError: log() needs a number greater than 0, not 0'),
        ('log(5, 0)', "ValueError: log(5, 0) isn't defined: log() needs a number greater than 0"),
        ('math.fmod(1, 0)', "ValueError: fmod() isn't defined for 1, 0"),
        ('factorial(-1)', 'ValueError: factorial() not defined for negative values'),  # (already clear)
    ],
)
def test_6_errors_read_as_python_would_say_them(
    app: App, capsys: pytest.CaptureFixture[str], line: str, expected: str
) -> None:
    assert lines(run(app, capsys, line)) == [expected]


@pytest.mark.parametrize(
    ('line', 'expected'),
    [
        ('1/0', 'ZeroDivisionError: division by zero'),
        ('sqrt(-1)', "ValueError: sqrt() needs a number that isn't negative, not -1"),
        ('exp(1000)', 'OverflowError: exp(): the result is too large to represent'),
    ],
)
def test_6_the_same_with_decimal_off(app: App, capsys: pytest.CaptureFixture[str], line: str, expected: str) -> None:
    run(app, capsys, 'decimal off')
    assert lines(run(app, capsys, line)) == [expected]


@pytest.mark.parametrize(
    ('line', 'what'),
    [
        ('f = lambda n: n * 2', 'a function'),
        ('lambda n: n', 'a function'),
        ('abs', 'a function'),
        ('int', 'a class'),
        ('math', 'a module'),
        ('import os', None),
    ],
)
def test_7_code_isnt_copied(
    app: App, capsys: pytest.CaptureFixture[str], clipboard: FakeClipboard, line: str, what: str | None
) -> None:
    copies = clipboard.copies
    run(app, capsys, 'clipboard on', '5')
    before = len(copies)
    run(app, capsys, line)
    assert len(copies) == before  # nothing new copied automatically
    out = run(app, capsys, 'copy')
    if what is None:  # an import isn't a result: "copy" still copies the one before it
        assert 'Copied 5' in out
    else:
        assert f'Nothing to copy: the last result is {what}' in out
        assert '0x' not in out


def test_7_math_shows_briefly(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert lines(run(app, capsys, 'math')) == ["<module 'math' (calc's own)>"]


def test_8_units_alone_is_the_overview(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'convert')
    out = run(app, capsys, 'units')
    assert out == run(app, capsys, 'kinds')
    assert 'units all' in out and len(out.splitlines()) < 25
    assert len(run(app, capsys, 'units all').splitlines()) > 150
    assert 'Unknown kind of unit "nope"' in run(app, capsys, 'units nope')


def test_9_copy_after_a_convert_overview(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'convert', '5 km')
    out = run(app, capsys, 'copy')
    assert 'Nothing to copy: the last result is in several units (convert it to one, e.g. "to mi"' in out
    run(app, capsys, 'to mi')
    assert 'Copied 3.10685' in run(app, capsys, 'copy')


def test_10_sum_mode_reads_the_same_in_calc_and_time(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    calc = run(app, capsys, 'sum', '5', '-2', 'sum').split('\n\n')
    time = run(app, capsys, 'time', 'sum', '0:05', '-0:02', 'sum').split('\n\n')[1:]
    assert [part.splitlines()[0] for part in calc[:4]] == [
        'Sum mode is now enabled: each number you enter is added to the total',
        'Added 5 to the total',
        'Subtracted 2 from the total',
        'Sum mode is now disabled',
    ]
    assert [part.splitlines()[0] for part in time[:4]] == [
        'Sum mode is now enabled: each duration you enter is added to the total',
        'Added 0:05 to the total',
        'Subtracted 0:02 from the total',
        'Sum mode is now disabled',
    ]
    assert calc[3].splitlines()[1] == 'Final total: 3' and time[3].splitlines()[1].startswith('Final total: 0:03')


@pytest.mark.parametrize(
    ('mode', 'line', 'expected'),
    [
        ('calc', 'list', 'There are no entries in the sum yet: enter "sum" to start a running total'),
        ('calc', 'undolimit 0', 'Undo limit is now 0'),
        ('calc', 'saves', 'Nothing has been saved yet: enter "save NAME" to save your variables'),
        ('calc', 'load nope', 'Error: There are no saved variables called "nope" (nothing has been saved yet)'),
        ('time', 'blah', 'Error: Unknown word "blah": enter "help" to see what time mode understands'),
        ('convert', '5 qqqq to m', 'Error: Unknown unit "qqqq": enter "kinds" to see the kinds of unit'),
    ],
)
def test_11_messages_have_one_punctuation_style(
    app: App, capsys: pytest.CaptureFixture[str], tmp_path: Path, mode: str, line: str, expected: str
) -> None:
    from calc.modes.calc import CalcMode
    from calc.modes.calc.saves import SaveStore

    calc = app.modes['calc']
    assert isinstance(calc, CalcMode)
    calc.saves = SaveStore(tmp_path)
    run(app, capsys, mode)
    out = lines(run(app, capsys, line))
    assert out[0] == expected
    assert not out[0].endswith('.')
    if line == 'undolimit 0':
        assert lines(run(app, capsys, 'undo')) == ['Undo is turned off: enter "undolimit 50" to turn it on']


def test_12_the_fuse_rating_error_is_a_plain_list(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'fuses')
    out = lines(run(app, capsys, 'mini 99 5'))
    assert out == [
        'Error: There is no 99 A mini fuse: they come in 2 A, 3 A, 4 A, 5 A, 7.5 A, 10 A, 15 A, 20 A, 25 A, or 30 A'
    ]


@pytest.mark.parametrize('line', ['mini 10 -5', 'mini -10 5', 'mini 10 -5mv'])
def test_13_negative_readings(app: App, capsys: pytest.CaptureFixture[str], line: str) -> None:
    run(app, capsys, 'fuses')
    assert "can't be negative" in run(app, capsys, line)
    assert 'Expected [fuse-type]' in run(app, capsys, 'mini 10 abc')


def test_14_no_colons_in_the_status_bar(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, '5')
    assert app.status_line().endswith('1 undo step')
    run(app, capsys, '6')
    assert app.status_line().endswith('2 undo steps')
    run(app, capsys, 'convert', '5 ft to m')
    assert 'last result 1.524 m' in app.status_line()
    run(app, capsys, 'fuses', 'mini 10 5')
    assert 'mini fuses' in app.status_line()
    for mode in ('calc', 'time', 'convert', 'fuses'):
        run(app, capsys, mode)
        assert ': ' not in app.status_line(), mode  # (time mode's clock, 5:02pm, has a colon of its own)
