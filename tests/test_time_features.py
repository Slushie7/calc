"""Time mode's 2.4 additions: #1, #3, #4, #5, #28-#31, #36, #39, #40."""

import datetime as dt

import pytest
from helpers import run

from calc.app import App
from calc.errors import CalcError
from calc.modes.time import TimeMode
from calc.modes.time.dates import calendar_request
from calc.settings import Settings
from calc.style import strip_ansi

NOW = dt.datetime(2026, 11, 26, 14, 40, 12)  # a Thursday afternoon
TODAY = NOW.date()


@pytest.fixture
def mode() -> TimeMode:
    return TimeMode(Settings(), lambda: NOW)


@pytest.fixture
def timeapp(capsys: pytest.CaptureFixture[str]) -> App:
    """An app in time mode, with the clock fixed at NOW."""
    app = App(Settings(), copier=lambda text: None)
    mode = app.modes['time']
    assert isinstance(mode, TimeMode)
    mode.engine.now = lambda: NOW
    run(app, capsys, 'time')
    return app


def lines(mode: TimeMode, text: str) -> list[str]:
    output = mode.evaluate(text)
    assert output is not None
    return strip_ansi(output.text).splitlines()


def result(mode: TimeMode, text: str) -> str:
    return lines(mode, text)[0]


def notes(mode: TimeMode, text: str) -> list[str]:
    return lines(mode, text)[1:]


def printed(app: App, capsys: pytest.CaptureFixture[str], *text: str) -> list[str]:
    return [line for line in run(app, capsys, *text).splitlines() if line]


# ----------------------------------------------------------------------------------------------
# #1: notes leave out zero parts
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('text', 'note'),
    [
        ('0:30 + 5 min', '(0:30 read as 30 minutes, not minutes and seconds)'),
        ('5:00 + 5 min', '(5:00 read as 5 hours, not minutes and seconds; for a time of day, write 5:00am or 5:00pm)'),
        (
            '1:01 + 5 min',
            '(1:01 read as 1 hour 1 minute, not minutes and seconds; for a time of day, write 1:01am or 1:01pm)',
        ),
        ('0:00 + 5 min', '(0:00 read as 0 minutes, not minutes and seconds)'),
    ],
)
def test_notes_leave_out_zero_parts(mode: TimeMode, text: str, note: str) -> None:
    assert notes(mode, text) == [note]


def test_one_minute_is_singular(mode: TimeMode) -> None:
    assert result(mode, '0:01') == '0:01 (1 minute)'


# ----------------------------------------------------------------------------------------------
# #3: mixed numbers and fractions
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('1 1/2 hours', '1:30 (1.5 hours)'),
        ('1/2 hour', '0:30 (30 minutes)'),
        ('3/4 hour in minutes', '45 minutes'),
        ('2 1/4 days in hours', '54 hours'),
        ('1 hour 30', '1:30 (1.5 hours)'),  # a bare number after hours is minutes
        ('2 hours 15 + 1:00', '3:15 (3.25 hours)'),
        ('2 minutes 15', '0:02:15 (2.25 minutes)'),  # after minutes, seconds
        ('1 hour 30 minutes 15', '1:30:15 (1.5042 hours)'.replace('1.5042', '≈1.5042')),
        ('half an hour', '0:30 (30 minutes)'),
        ('half hour', '0:30 (30 minutes)'),
        ('half a day in hours', '12 hours'),
        ('9:30am + 1 1/2 hours', '11:00am'),
        ('1/2', '1/2/2026 (Friday)'),  # on its own, still a date
        ('1/2/26', '1/2/2026 (Friday)'),
    ],
)
def test_amounts(mode: TimeMode, text: str, expected: str) -> None:
    assert result(mode, text) == expected


def test_fraction_needs_a_whole_number_of_months(mode: TimeMode) -> None:
    with pytest.raises(CalcError, match='whole numbers'):
        mode.evaluate('1 1/2 months')


# ----------------------------------------------------------------------------------------------
# #4: ranges
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('9:30am to 5pm', '7:30 (7.5 hours)'),
        ('9:30am to 5PM', '7:30 (7.5 hours)'),
        ('9am to 12:30pm + 1:15pm to 5:45pm', '8:00'),  # two shifts
        ('9:30am to 5pm - 0:30', '7:00'),  # less a lunch break
        ('(9:30am to 5pm) * 5', '37:30 (37.5 hours)'),
        ('5/16/26 to 6/1/26', '16 days (2 weeks 2 days)'),
        ('5/16/26 9am to 5/17/26 5pm', '1 day 8:00 (32 hours)'),
        ('9:30am to 5pm in hours', '7.5 hours'),
        ('9:30am to 5pm to minutes', '450 minutes'),  # "to <unit>" is still a conversion
        ('5 hours to minutes', '300 minutes'),
        ('9am to noon', '3:00'),
    ],
)
def test_ranges(mode: TimeMode, text: str, expected: str) -> None:
    assert result(mode, text) == expected


def test_overnight_range(mode: TimeMode) -> None:
    assert lines(mode, '10pm to 6am') == ['8:00', '(overnight: 6:00am is taken as the next day)']
    assert notes(mode, '9am to 5pm') == []


def test_bare_times_in_a_range(mode: TimeMode) -> None:
    assert lines(mode, '9:30 to 5:00pm') == ['7:30 (7.5 hours)', '(9:30 read as 9:30am; add am or pm to be sure)']


@pytest.mark.parametrize('text', ['9am to 5', '9am to 5/16/26', '5 hours to 6 hours'])
def test_bad_ranges(mode: TimeMode, text: str) -> None:
    with pytest.raises(CalcError):
        mode.evaluate(text)


# ----------------------------------------------------------------------------------------------
# #5: the last result stays what it was before a conversion
# ----------------------------------------------------------------------------------------------


def test_last_result_survives_a_conversion(mode: TimeMode) -> None:
    assert result(mode, '7:30 + 4:51 in hours') == '12.35 hours'
    assert result(mode, '+= 1:00') == '13:21 (13.35 hours)'
    assert result(mode, 'in minutes') == '801 minutes'
    assert result(mode, 'ans') == '13:21 (13.35 hours)'
    mode.evaluate('9:30pm in 24h')
    assert result(mode, '+= 1:00') == '10:30pm'


def test_display_request_on_its_own_uses_what_was_shown(timeapp: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(timeapp, capsys, '90 minutes in hours')
    assert printed(timeapp, capsys, 'as fraction') == ['1 1/2 hours']


# ----------------------------------------------------------------------------------------------
# #39 and #40: clock setting, in iso, in h:mm
# ----------------------------------------------------------------------------------------------


def test_clock_setting(timeapp: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert printed(timeapp, capsys, 'clock 24') == ['Clock is now 24-hour']
    assert timeapp.settings.twenty_four
    assert printed(timeapp, capsys, '9:30am + 5 hours') == ['14:30']
    assert printed(timeapp, capsys, '5/16/26 9:30pm') == ['5/16/2026 21:30 (Saturday)']
    assert printed(timeapp, capsys, '2:30pm in 12h') == ['2:30pm']  # still works for one result
    assert 'Error' in run(timeapp, capsys, 'clock 13')
    run(timeapp, capsys, 'clock 12')
    assert printed(timeapp, capsys, '9:30am + 5 hours') == ['2:30pm']


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('5/16/26 in iso', '2026-05-16 (Saturday)'),
        ('5/16/26 9:30am as iso', '2026-05-16T09:30 (Saturday)'),
        ('5/16/26 9:30:15am in iso', '2026-05-16T09:30:15 (Saturday)'),
        ('7:45:30 in h:mm:ss', '7:45:30'),
        ('7:45 in h:mm:ss', '7:45:00'),
        ('7:45:30 in h:mm', '≈7:46'),
        ('7:30 + 4:51 to h:mm', '12:21'),
        ('5/16/26 - 1/20/26 in h:mm', '2784:00'),
        ('7.75 in h:mm', '7:45'),
        ('90 minutes in h:mm', '1:30'),
    ],
)
def test_formats(mode: TimeMode, text: str, expected: str) -> None:
    assert result(mode, text) == expected


def test_a_number_in_h_mm_is_hours(mode: TimeMode) -> None:
    assert notes(mode, '7.75 in h:mm') == ['(7.75 taken as hours)']


@pytest.mark.parametrize(
    ('text', 'message'),
    [
        ('9:30am in iso', 'Only a date can be shown as an ISO date'),
        ('5/16/26 in h:mm', 'needs a duration'),
        ('1 month in h:mm', 'Months and years vary'),
    ],
)
def test_format_errors(mode: TimeMode, text: str, message: str) -> None:
    with pytest.raises(CalcError, match=message):
        mode.evaluate(text)


# ----------------------------------------------------------------------------------------------
# #30: until and since
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('until 5pm', '2:19:48 (2.33 hours)'),  # it's 2:40:12pm
        ('since 9am', '5:40:12 (5.67 hours)'),
        ('until 12/25/26', '29 days (4 weeks 1 day)'),
        ('since 1/1/26', '329 days (47 weeks; 10 months 25 days)'),
        ('days until 12/25/26', '29 days'),
        ('weeks until 12/24/26', '4 weeks'),
        ('workdays until 12/25/26', '21 workdays'),
        ('hours until 5pm', '2.33 hours'),
        ('until 12/25/26 - 1 day', '28 days (4 weeks)'),
        ('until 11/27/26 2:40:12pm', '1 day'),
    ],
)
def test_until_and_since(mode: TimeMode, text: str, expected: str) -> None:
    assert result(mode, text) == expected


def test_until_a_time_that_has_passed(mode: TimeMode) -> None:
    assert lines(mode, 'until 9am') == ['18:19:48 (18.33 hours)', "(9:00am: it's passed today, so tomorrow's)"]


def test_since_a_time_still_to_come(mode: TimeMode) -> None:
    assert notes(mode, 'since 5pm') == ["(5:00pm: it's still to come today, so yesterday's)"]


def test_until_needs_a_date_or_time(mode: TimeMode) -> None:
    with pytest.raises(CalcError, match='"until" needs a date or a time of day, not a duration'):
        mode.evaluate('until 5 hours')


# ----------------------------------------------------------------------------------------------
# #28: info
# ----------------------------------------------------------------------------------------------


def test_info_on_a_date(timeapp: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert printed(timeapp, capsys, 'info 5/16/26') == [
        'Saturday, May 16, 2026',
        'Day 136 of 365, with 229 days left in the year',
        'ISO week 20 (2026-W20-6), quarter 2',
        "2026 isn't a leap year",
        '194 days (27 weeks 5 days; 6 months 10 days) ago',
    ]


def test_info_today_and_leap_years(timeapp: App, capsys: pytest.CaptureFixture[str]) -> None:
    out = printed(timeapp, capsys, 'info')
    assert out[0] == 'Thursday, November 26, 2026'
    assert out[-1] == 'Today'
    out = printed(timeapp, capsys, 'info 2/29/2028')
    assert out[1] == 'Day 60 of 366, with 306 days left in the year'
    assert out[3] == '2028 is a leap year'
    assert out[4].startswith('In 460 days')
    assert printed(timeapp, capsys, 'info tomorrow')[-1] == 'In 1 day'
    assert printed(timeapp, capsys, 'info 1/1/2027')[2] == 'ISO week 53 (2026-W53-5), quarter 1'


def test_info_errors(timeapp: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert 'Error: "info" needs a date, not a time of day' in run(timeapp, capsys, 'info 9:30am')
    assert 'Error' in run(timeapp, capsys, 'info 2/30/26')


# ----------------------------------------------------------------------------------------------
# #29: age
# ----------------------------------------------------------------------------------------------


def test_age_before_this_years_birthday(timeapp: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert printed(timeapp, capsys, 'age 12/25/1990') == [
        '35 years 11 months 1 day old (13,120 days)',
        'Next birthday: 12/25/2026 (Friday), in 29 days, turning 36',
    ]


def test_age_after_this_years_birthday(timeapp: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert printed(timeapp, capsys, 'age 3/4/1990') == [
        '36 years 8 months 22 days old (13,416 days)',
        'Next birthday: 3/4/2027 (Thursday), in 98 days, turning 37',
    ]


def test_age_on_the_birthday(timeapp: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert printed(timeapp, capsys, 'age 11/26/1990') == ['36 years old (13,149 days)', 'Birthday: today, turning 36']


def test_age_on_another_date(timeapp: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert printed(timeapp, capsys, 'age 3/4/1990 on 12/25/2026')[0] == (
        '36 years 9 months 21 days old on 12/25/2026 (13,445 days)'
    )


def test_age_born_on_february_29(timeapp: App, capsys: pytest.CaptureFixture[str]) -> None:
    out = printed(timeapp, capsys, 'age 2/29/2000')
    assert out[1] == 'Next birthday: 2/28/2027 (Sunday), in 94 days, turning 27'
    assert out[2] == '(born on February 29: in a year without one, the birthday is taken as February 28)'
    out = printed(timeapp, capsys, 'age 2/29/2000 on 2/29/2028')
    assert out == ['28 years old on 2/29/2028 (10,227 days)', 'Birthday: that day, turning 28']


def test_age_errors(timeapp: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert 'Error: 12/1/2026 is after 11/26/2026, so there is no age yet' in run(timeapp, capsys, 'age 12/1/2026')
    assert 'Error: Give a date of birth' in run(timeapp, capsys, 'age')
    assert 'needs a date' in run(timeapp, capsys, 'age 5pm')


# ----------------------------------------------------------------------------------------------
# #31: cal
# ----------------------------------------------------------------------------------------------


def test_cal_this_month_marks_today(timeapp: App, capsys: pytest.CaptureFixture[str]) -> None:
    capsys.readouterr()
    timeapp.process('cal')
    raw = capsys.readouterr().out
    assert '\x1b[7m26' in raw
    assert strip_ansi(raw).strip('\n').splitlines() == [
        '   November 2026',
        'Su Mo Tu We Th Fr Sa',
        ' 1  2  3  4  5  6  7',
        ' 8  9 10 11 12 13 14',
        '15 16 17 18 19 20 21',
        '22 23 24 25 26 27 28',
        '29 30',
    ]


def test_cal_another_month_marks_nothing(timeapp: App, capsys: pytest.CaptureFixture[str]) -> None:
    capsys.readouterr()
    timeapp.process('cal May')
    raw = capsys.readouterr().out
    assert '\x1b[7m' not in raw
    assert strip_ansi(raw).splitlines()[:3] == ['      May 2026', 'Su Mo Tu We Th Fr Sa', '                1  2']
    timeapp.process('cal 11/2027')
    assert '\x1b[7m' not in capsys.readouterr().out  # the same month in another year


def test_cal_year(timeapp: App, capsys: pytest.CaptureFixture[str]) -> None:
    capsys.readouterr()
    timeapp.process('cal 2026')
    raw = capsys.readouterr().out
    assert raw.count('\x1b[7m') == 1
    out = strip_ansi(raw).splitlines()
    assert out[0].strip() == '2026'
    assert out[2].split() == ['January', 'February', 'March']
    assert out[3] == 'Su Mo Tu We Th Fr Sa   Su Mo Tu We Th Fr Sa   Su Mo Tu We Th Fr Sa'
    assert out[4] == '             1  2  3    1  2  3  4  5  6  7    1  2  3  4  5  6  7'
    assert sum(line.split().count('December') for line in out) == 1


@pytest.mark.parametrize(
    ('argument', 'expected'),
    [
        ('', (2026, 11, None)),
        ('May', (2026, 5, None)),
        ('sept', (2026, 9, None)),
        ('May 2027', (2027, 5, None)),
        ('May, 2027', (2027, 5, None)),
        ('5/2027', (2027, 5, None)),
        ('5/27', (2027, 5, None)),
        ('5/99', (1999, 5, '99 read as 1999')),  # (2.5: the same 80-back, 20-ahead window as 5/16/99)
        ('2027', (2027, None, None)),
    ],
)
def test_cal_arguments(argument: str, expected: tuple[int, int | None, str | None]) -> None:
    assert calendar_request(argument, TODAY) == expected


@pytest.mark.parametrize('argument', ['13/2026', 'foo', 'May 26', '0', '10000', 'May 2026 extra'])
def test_cal_bad_arguments(argument: str) -> None:
    with pytest.raises(CalcError):
        calendar_request(argument, TODAY)


# ----------------------------------------------------------------------------------------------
# #36: sum mode
# ----------------------------------------------------------------------------------------------


def test_sum_mode(timeapp: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert printed(timeapp, capsys, 'sum') == [
        'Sum mode is now enabled: each duration you enter is added to the total',
        'Total: 0:00 (0 hours)',
    ]
    assert timeapp.mode.prompt == 'time sum >>> '
    assert printed(timeapp, capsys, '7:30') == ['Added 7:30 to the total', 'Total: 7:30 (7.5 hours)']
    assert printed(timeapp, capsys, '9:30am to 5PM') == ['Added 7:30 to the total', 'Total: 15:00 (15 hours)']
    assert printed(timeapp, capsys, '4:51 + 8:56 + 9:01 - 0:30') == [
        'Added 22:18 to the total',
        'Total: 37:18 (37.3 hours)',
    ]
    assert printed(timeapp, capsys, '-1:00') == ['Subtracted 1:00 from the total', 'Total: 36:18 (36.3 hours)']
    assert timeapp.mode.last_copy == '36:18'
    assert printed(timeapp, capsys, 'list') == [
        '    1.    7:30   total    7:30',
        '    2.    7:30   total   15:00',
        '    3.   22:18   total   37:18',
        '    4.   -1:00   total   36:18',
    ]
    assert printed(timeapp, capsys, 'undo') == ['Undid "-1:00" (4 more steps can be undone)']
    assert printed(timeapp, capsys, 'sum') == ['Sum mode is now disabled', 'Final total: 37:18 (37.3 hours)']
    assert timeapp.mode.prompt == 'time >>> '
    assert len(printed(timeapp, capsys, 'list')) == 3


@pytest.mark.parametrize(
    ('text', 'message'),
    [
        ('9:30am', 'only durations can be added up, not a time of day'),
        ('5/16/26', 'only durations can be added up, not a date'),
        ('1 month', "months, years and workdays can't be added up"),
        ('+= 1:00', 'enter just the duration, not "+="'),
    ],
)
def test_sum_mode_refuses(timeapp: App, capsys: pytest.CaptureFixture[str], text: str, message: str) -> None:
    run(timeapp, capsys, 'sum')
    assert message in run(timeapp, capsys, text)
    assert 'Total: 0:00' in run(timeapp, capsys, '0:00')


def test_list_without_a_sum(timeapp: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert 'There are no entries in the sum yet: enter "sum" to start' in run(timeapp, capsys, 'list')


def test_time_command_words_dont_clash_with_calc(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    # "info", "age" and "cal" are only commands in time mode
    run(app, capsys, 'age = 3', 'cal = 4')
    assert printed(app, capsys, 'age + cal') == ['7']
