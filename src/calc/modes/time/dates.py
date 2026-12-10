"""Facts about dates for time mode's commands: info (#28), age (#29) and cal (#31).

Each function returns plain text lines; `highlight` marks today in a calendar.
"""

import calendar
import datetime as dt
import re
from collections.abc import Callable
from typing import Final

from ...errors import CalcError
from ...style import plural
from .context import full_year
from .tokens import MONTH_NAMES, MONTHS
from .values import WEEKDAYS, add_months, calendar_difference, calendar_text, date_text, weeks_and_days

_WIDTH: Final = 20  # a month's calendar: 7 columns of 2 digits and a space


def info_lines(date: dt.date, today: dt.date) -> list[str]:
    """Weekday, day of the year, ISO week, quarter, days left, leap year, and how far from today."""
    year_days = 366 if calendar.isleap(date.year) else 365
    day_of_year = date.timetuple().tm_yday
    left = year_days - day_of_year
    iso_year, iso_week, iso_day = date.isocalendar()
    leap = 'is a leap year' if calendar.isleap(date.year) else "isn't a leap year"
    return [
        f'{WEEKDAYS[date.weekday()]}, {MONTH_NAMES[date.month - 1]} {date.day}, {date.year}',
        f'Day {day_of_year} of {year_days}, with {left} {plural(left, "day")} left in the year',
        f'ISO week {iso_week} ({iso_year}-W{iso_week:02}-{iso_day}), quarter {(date.month - 1) // 3 + 1}',
        f'{date.year} {leap}',
        distance_text(date, today),
    ]


def distance_text(date: dt.date, today: dt.date) -> str:
    """ "Today", "In 170 days (24 weeks 2 days)", "10 days ago"."""
    days = (date - today).days
    if days == 0:
        return 'Today'
    count = abs(days)
    extra = f' ({weeks_and_days(count)})' if count >= 7 else ''
    if count >= 60:
        start, end = sorted((today, date))
        extra = extra[:-1] + f'; {calendar_text(*calendar_difference(start, end))})'
    amount = f'{count:,} {plural(count, "day")}{extra}'
    return f'In {amount}' if days > 0 else f'{amount[0].upper()}{amount[1:]} ago'


def age_lines(born: dt.date, on: dt.date, *, today: dt.date) -> list[str]:
    """How old someone born on `born` is on `on`, and when their next birthday is after that."""
    if born > on:
        raise CalcError(f'{date_text(born)} is after {date_text(on)}, so there is no age yet')
    years, months, days = calendar_difference(born, on)
    total = (on - born).days
    when = '' if on == today else f' on {date_text(on)}'
    lines = [f'{calendar_text(years, months, days)} old{when} ({total:,} {plural(total, "day")})']
    birthday, moved = _birthday(born, years + (1 if (months or days) else 0))
    if birthday == on:
        lines.append(f'Birthday: {"today" if on == today else "that day"}, turning {years}')
    else:
        away = (birthday - on).days
        lines.append(
            f'Next birthday: {date_text(birthday)} ({WEEKDAYS[birthday.weekday()]}),'
            f' in {away} {plural(away, "day")}, turning {years + 1}'
        )
    if moved:
        lines.append('(born on February 29: in a year without one, the birthday is taken as February 28)')
    return lines


def _birthday(born: dt.date, age: int) -> tuple[dt.date, bool]:
    """The birthday on which someone turns `age`, and whether it had to move from February 29."""
    return add_months(born, age * 12)


# ----------------------------------------------------------------------------------------------
# cal
# ----------------------------------------------------------------------------------------------

_MONTH_YEAR_PAT: Final = re.compile(r'(\d{1,2})/(\d{2}|\d{4})')
_YEAR_PAT: Final = re.compile(r'\d{4}')


def calendar_request(argument: str, today: dt.date) -> tuple[int, int | None, str | None]:
    """(year, month) for "cal", "cal 5/2026", "cal May", "cal May 2026"; (year, None) for "cal 2026"; and a note
    when a 2-digit year is read as another century ("cal 5/99" is May 1999, as 5/16/99 is in 1999)."""
    text = argument.strip().lower().replace(',', ' ')
    if not text:
        return today.year, today.month, None
    if m := _MONTH_YEAR_PAT.fullmatch(text):
        month = int(m.group(1))
        year, note = full_year(int(m.group(2)), m.group(2), today.year)
        return (*_checked(year, month), note)
    if _YEAR_PAT.fullmatch(text):
        return (*_checked(int(text), None), None)
    words = text.split()
    if words and words[0].rstrip('.') in MONTHS and len(words) <= 2:
        month = MONTHS[words[0].rstrip('.')]
        if len(words) == 1:
            return today.year, month, None
        if _YEAR_PAT.fullmatch(words[1]):
            return (*_checked(int(words[1]), month), None)
    raise CalcError(f'Expected "cal", "cal 5/2026", "cal May", "cal May 2026" or "cal 2026", not "cal {argument}"')


def _checked(year: int, month: int | None) -> tuple[int, int | None]:
    if not 1 <= year <= 9999:
        raise CalcError('Years go from 1 to 9999')
    if month is not None and not 1 <= month <= 12:
        raise CalcError(f'There is no month {month}: months go from 1 to 12')
    return year, month


def month_lines(year: int, month: int, today: dt.date, highlight: Callable[[str], str]) -> list[str]:
    """A month's calendar, weeks starting on Sunday, with today marked when it's in that month."""
    title = f'{MONTH_NAMES[month - 1]} {year}'
    lines = [title.center(_WIDTH).rstrip(), 'Su Mo Tu We Th Fr Sa']
    for week in calendar.Calendar(firstweekday=6).monthdayscalendar(year, month):
        cells = []
        for day in week:
            cell = f'{day:2}' if day else '  '
            if day and dt.date(year, month, day) == today:
                cell = highlight(cell)
            cells.append(cell)
        lines.append(' '.join(cells).rstrip())
    return lines


def year_lines(year: int, today: dt.date, highlight: Callable[[str], str]) -> list[str]:
    """A whole year, three months across."""
    lines = [str(year).center(_WIDTH * 3 + 6).rstrip(), '']
    for first in range(1, 13, 3):
        months = [month_lines(year, month, today, highlight)[1:] for month in range(first, first + 3)]
        names = [MONTH_NAMES[month - 1].center(_WIDTH) for month in range(first, first + 3)]
        lines.append('   '.join(names).rstrip())
        for row in range(max(len(month) for month in months)):
            cells = [_pad(month[row] if row < len(month) else '') for month in months]
            lines.append('   '.join(cells).rstrip())
        lines.append('')
    return lines[:-1]


def _pad(line: str) -> str:
    visible = len(re.sub(r'\x1b\[[0-9;]*m', '', line))
    return line + ' ' * (_WIDTH - visible)
