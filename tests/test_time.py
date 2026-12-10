import datetime as dt
import re

import pytest

from calc.app import App
from calc.errors import CalcError
from calc.modes.time import TimeMode
from calc.modes.time.mode import EXAMPLES
from calc.settings import Settings
from calc.style import strip_ansi

NOW = dt.datetime(2026, 11, 26, 14, 40, 12)  # a Thursday


@pytest.fixture
def mode() -> TimeMode:
    return TimeMode(Settings(), lambda: NOW)


def lines(mode: TimeMode, text: str) -> list[str]:
    output = mode.evaluate(text)
    assert output is not None
    return strip_ansi(output.text).splitlines()


def result(mode: TimeMode, text: str) -> str:
    return lines(mode, text)[0]


def notes(mode: TimeMode, text: str) -> list[str]:
    return lines(mode, text)[1:]


# ----------------------------------------------------------------------------------------------
# The examples asked for
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('9:30am+ 5 hours 45 minutes', '3:15pm'),
        ('9:30 am - 5:45', '3:45am'),
        ('7:30+4:51+8:56 + 9:01', '30:18 (30.3 hours)'),
        ('9:30am + 25:45', '11:15am (next day)'),  # 35:15 after midnight: 11:15am the following day
        ('5/16/26 - 1/20/26', '116 days (16 weeks 4 days; 3 months 26 days)'),
    ],
)
def test_requested_examples(mode: TimeMode, text: str, expected: str) -> None:
    assert result(mode, text) == expected


@pytest.mark.parametrize(('text', 'expected', 'comment'), EXAMPLES)
def test_help_examples(mode: TimeMode, text: str, expected: str, comment: str) -> None:
    assert result(mode, text) == expected, comment


# ----------------------------------------------------------------------------------------------
# Assumptions are announced only where they matter
# ----------------------------------------------------------------------------------------------


def test_adding_bare_hm_values_needs_no_note(mode: TimeMode) -> None:
    # hours:minutes or minutes:seconds, the sum is 30:18 either way
    assert notes(mode, '7:30+4:51+8:56+9:01') == []
    assert notes(mode, '2:30 * 3') == []
    assert notes(mode, '8:00 / 0:20') == []


@pytest.mark.parametrize(
    ('text', 'note'),
    [
        ('9:30 am - 5:45', "(5:45 read as 5 hours 45 minutes; if it's a time of day, add am or pm)"),
        # (2.5: beside a unit, an h:mm could also have been a time of day, so the note says how to write one)
        (
            '9:30 + 5 min',
            '(9:30 read as 9 hours 30 minutes, not minutes and seconds; for a time of day, write 9:30am or 9:30pm)',
        ),
        ('7:30 + 4:51 in hours', '(7:30 and 4:51 read as hours and minutes, not minutes and seconds)'),
        ('5:45 in minutes', '(5:45 read as 5 hours 45 minutes, not minutes and seconds)'),
        ('1:01 + 1:02:03', '(1:01 read as 1 hour 1 minute, not minutes and seconds)'),  # h:mm:ss is definite
        ('5/16/26 9:30 + 1 hour', '(9:30 read as 9:30am; add am or pm to be sure)'),
        ('9:30 - 5:00pm', '(9:30 read as 9:30am; add am or pm to be sure)'),
        ('5/16 + 1 day', '(5/16 read as 5/16/2026)'),
        ('May 16 + 1 day', '(May 16 read as 5/16/2026)'),
        ('5/16/70 + 1 day', '(70 read as 1970)'),
        ('1/31/26 + 1 month', '(1/31/2026 has no match that month, so the last day was used)'),
        ('5/16/26 + 1:30', '(5/16/2026 taken as starting at midnight)'),
        ('6:00am - 10:00pm', '(or 8:00 if 6:00am is on the next day)'),
        ('5/16/26 + 3 workdays', "(weekends skipped, but holidays aren't)"),
    ],
)
def test_assumptions_that_matter_are_noted(mode: TimeMode, text: str, note: str) -> None:
    assert note in notes(mode, text)


@pytest.mark.parametrize(
    'text', ['9:30am + 5 hours 45 minutes', '5/16/26 - 1/20/26', '5/16/26 21:30', '5/16/26 12:30', '5/16/46', 'noon']
)
def test_unambiguous_input_gets_no_notes(mode: TimeMode, text: str) -> None:
    assert notes(mode, text) == []


def test_three_part_times_are_hours_minutes_seconds(mode: TimeMode) -> None:
    assert result(mode, '0:05:45 * 2') == '0:11:30 (11.5 minutes)'
    assert result(mode, '1:02:03.5 + 0:00:00.25') == '1:02:03.75 (≈1.0344 hours)'


# ----------------------------------------------------------------------------------------------
# Times of day
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('9am + 30 min', '9:30am'),
        ('9 pm + 1h', '10:00pm'),
        ('9:30 a.m. + 1 hour', '10:30am'),
        ('9:30p + 1 hour', '10:30pm'),
        ('12:15am + 1 hour', '1:15am'),
        ('12pm + 1 hour', '1:00pm'),
        ('noon - 1 minute', '11:59am'),
        ('midnight + 90 min', '1:30am'),
        ('11pm + 50 hours', '1:00am (3 days later)'),
        ('1am - 2 hours', '11:00pm (previous day)'),
        ('1am - 50 hours', '11:00pm (3 days earlier)'),
        ('9:30:15am + 30 s', '9:30:45am'),
        ('5:00pm - 9:30am', '7:30 (7.5 hours)'),
        ('10:15pm in 24h', '22:15'),
        ('9:30am in 24h', '9:30'),
        ('10:15pm in 12-hour', '10:15pm'),
    ],
)
def test_times_of_day(mode: TimeMode, text: str, expected: str) -> None:
    assert result(mode, text) == expected


# ----------------------------------------------------------------------------------------------
# Durations
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('5h45m', '5:45 (5.75 hours)'),
        ('5 hrs and 45 mins', '5:45 (5.75 hours)'),
        ('1.5 h', '1:30 (1.5 hours)'),
        ('90 min', '1:30 (1.5 hours)'),
        ('30 s', '0:00:30 (0.5 minutes)'),
        ('5 hours', '5:00'),
        ('2 days', '2 days'),
        ('3 weeks', '21 days (3 weeks)'),
        ('1 day + 2:30', '1 day 2:30 (26.5 hours)'),
        ('1 year 2 months', '1 year 2 months'),
        ('-0:30', '-0:30 (-30 minutes)'),
        ('7:30 - 8:00', '-0:30 (-30 minutes)'),
        ('(1:30 + 0:30) * 2', '4:00'),
        ('5:45 in minutes', '345 minutes'),
        ('1 hour in minutes', '60 minutes'),
        ('1 minute in minutes', '1 minute'),
        ('2 weeks in days', '14 days'),
        ('18 months in years', '1.5 years'),
        ('1 day in hours', '24 hours'),
    ],
)
def test_durations(mode: TimeMode, text: str, expected: str) -> None:
    assert result(mode, text) == expected


# ----------------------------------------------------------------------------------------------
# Dates
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('5/16/2026', '5/16/2026 (Saturday)'),
        ('2026-05-16', '5/16/2026 (Saturday)'),
        ('May 16, 2026', '5/16/2026 (Saturday)'),
        ('16 May 2026', '5/16/2026 (Saturday)'),
        ('Sept. 3 2026', '9/3/2026 (Thursday)'),
        ('today', '11/26/2026 (Thursday)'),
        ('tomorrow', '11/27/2026 (Friday)'),
        ('yesterday', '11/25/2026 (Wednesday)'),
        ('now', '11/26/2026 2:40:12pm (Thursday)'),
        ('tomorrow at 9am', '11/27/2026 9:00am (Friday)'),
        ('today at noon', '11/26/2026 12:00pm (Thursday)'),
        ('5/16/26 21:30', '5/16/2026 9:30pm (Saturday)'),
        ('12/25 - today', '29 days (4 weeks 1 day)'),
        ('1/20/26 - 5/16/26', '-116 days (-16 weeks 4 days; -3 months 26 days)'),
        ('1/1/24 - 1/1/23', '365 days (52 weeks 1 day; 1 year)'),
        ('3/1/24 - 2/1/24', '29 days (4 weeks 1 day; 1 month)'),
        ('5/16/26 3pm - 5/16/26 9:30am', '5:30 (5.5 hours)'),
        ('5/17/26 3pm - 5/16/26 9:30am', '1 day 5:30 (29.5 hours)'),
        ('1/31/26 + 1 month', '2/28/2026 (Saturday)'),
        ('1/31/24 + 1 month', '2/29/2024 (Thursday)'),
        ('3/31/26 - 1 month', '2/28/2026 (Saturday)'),
        ('5/16/26 + 1 year', '5/16/2027 (Sunday)'),
        ('5/16/26 + 2 weeks', '5/30/2026 (Saturday)'),
        ('3 days ago', '11/23/2026 (Monday)'),
        ('2 hours ago', '11/26/2026 12:40:12pm (Thursday)'),
        ('90 days from 5/16/26', '8/14/2026 (Friday)'),
        ('2 weeks before 12/25/26', '12/11/2026 (Friday)'),
        ('1 hour after 5/16/26 9am', '5/16/2026 10:00am (Saturday)'),
        ('5/16/26 - 1/20/26 in weeks', '16.57142857142857142857142857 weeks'),
    ],
)
def test_dates(mode: TimeMode, text: str, expected: str) -> None:
    assert result(mode, text) == expected


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('11/27/26 + 1 workday', '11/30/2026 (Monday)'),  # Friday + 1: Monday
        ('11/27/26 + 2 business days', '12/1/2026 (Tuesday)'),
        ('11/28/26 + 5 workdays', '12/4/2026 (Friday)'),  # from a Saturday
        ('11/26/26 + 5 workdays', '12/3/2026 (Thursday)'),  # a weekday: exactly a week
        ('12/1/26 - 1 workday', '11/30/2026 (Monday)'),
        ('11/30/26 - 1 workday', '11/27/2026 (Friday)'),
        ('12/25/26 - 11/26/26 in workdays', '21 workdays'),
        ('11/30/26 - 11/27/26 in workdays', '1 workday'),
    ],
)
def test_workdays(mode: TimeMode, text: str, expected: str) -> None:
    assert result(mode, text) == expected


# ----------------------------------------------------------------------------------------------
# Results carry on, and copy cleanly
# ----------------------------------------------------------------------------------------------


def test_continuing_from_the_last_result(mode: TimeMode) -> None:
    mode.evaluate('7:30 + 4:51')
    assert result(mode, '+= 8:56') == '21:17 (≈21.2833 hours)'
    assert result(mode, '+= 9:01') == '30:18 (30.3 hours)'
    assert result(mode, 'in hours') == '30.3 hours'
    mode.evaluate('9am')
    assert result(mode, 'ans + 15 min') == '9:15am'


@pytest.mark.parametrize(
    ('text', 'copy'),
    [
        ('9:30am + 5 hours 45 minutes', '3:15pm'),
        ('10pm + 9:15', '7:15am'),
        ('7:30+4:51+8:56+9:01', '30:18'),
        ('5/16/26 - 1/20/26', '116 days'),
        ('5/16/26 + 1 day', '5/17/2026'),
        ('5/16/26 9:30am', '5/16/2026 9:30am'),
        ('7:30 + 4:51 in hours', '12.35'),
        ('8:00 / 0:20', '24'),
    ],
)
def test_copied_text_can_be_pasted_back(mode: TimeMode, text: str, copy: str) -> None:
    output = mode.evaluate(text)
    assert output is not None and output.copy == copy
    assert mode.evaluate(copy) is not None  # time mode reads its own results


# ----------------------------------------------------------------------------------------------
# Errors
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('text', 'message'),
    [
        ('9:30am + 9:30am', "Can't add a time of day and a time of day: add a duration"),
        ('5 + 9:30', 'give the number a unit'),
        ('13:00pm', 'hours go from 1 to 12'),
        ('9:75', 'minutes and seconds go up to 59'),
        ('16/5/26', 'dates are month/day/year: did you mean 5/16'),
        ('2/30/26', "isn't a valid date"),
        ('5/16/123', 'Years have 2 or 4 digits'),
        ('1:30 / 0', 'Division by zero'),
        ('foo', 'Unknown word "foo"'),
        ('5 kg', 'Expected an operator'),
        ('5/16/26 + 1.5 months', 'whole numbers'),
        ('9am + 1 month', 'Months and years vary in length'),
        ('1 month in days', 'Months and years vary in length, so "in days" can\'t use them'),
        ('2 hours in workdays', 'between two dates'),
        ('5/16/26 * 2', "Can't multiply a date"),
        ('5/16/26 in minutes', 'needs a duration'),
        ('5:45 in 24h', 'Only a time of day'),
        ('+ 5 min', 'write "+= ..."'),
        ('in hours', 'no previous result'),
        ('hours', 'Expected a number before "hours"'),
        ('(1:30', 'Expected ")"'),
        ('1 1/2', 'Expected'),  # 2.4: "1 1/2 h" is now 1.5 hours (#3); a mixed number needs its unit
        ('5/16/26 9:30 - 25:45pm', 'hours go from 1 to 12'),
        ('9999-12-31 + 1 day', 'out of range'),
    ],
)
def test_errors(mode: TimeMode, text: str, message: str) -> None:
    with pytest.raises(CalcError, match=re.escape(message)):
        mode.evaluate(text)


# ----------------------------------------------------------------------------------------------
# Completion, help, and the app
# ----------------------------------------------------------------------------------------------


def test_completion(mode: TimeMode) -> None:
    def texts(text: str, explicit: bool = True) -> list[str]:
        return [s.text for s in mode.suggestions(text, explicit)]

    assert texts('5 h') == ['hours']
    assert texts('5:45 in m') == ['minutes', 'months']  # (months and years too since 2.5)
    assert 'tomorrow' in texts('to')
    assert texts('Sep') == ['sept', 'september']
    assert texts('5 ', explicit=False) == []  # nothing pops up unasked


def test_time_mode_in_the_app(capsys: pytest.CaptureFixture[str]) -> None:
    app = App(Settings(clipboard=False), copier=lambda text: None)
    app.process('time')
    app.process('9:30 am - 5:45')
    out = strip_ansi(capsys.readouterr().out)
    assert 'Time and Date Calculator' in out and '3:45am' in out and '5:45 read as' in out


@pytest.mark.parametrize('line', ['9:30am + 5 hours', '7:30 + 4:51 + 8:56', '9 am + 1 hour'])
def test_calc_mode_points_to_time_mode(capsys: pytest.CaptureFixture[str], line: str) -> None:
    app = App(Settings(clipboard=False), copier=lambda text: None)
    app.process(line)
    assert 'switch to time mode' in strip_ansi(capsys.readouterr().out)


def test_calc_mode_mentions_time_mode_for_dates(capsys: pytest.CaptureFixture[str]) -> None:
    app = App(Settings(clipboard=False), copier=lambda text: None)
    app.process('5/16/26 - 1/20/26')  # valid Python: worked out as division, with a pointer
    out = strip_ansi(capsys.readouterr().out)
    assert out.startswith('0.0100961538') and 'if those are dates' in out
    app.process('1/2 + 3')
    assert 'dates' not in capsys.readouterr().out
