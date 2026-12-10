"""The kinds of value time mode works with, and how each is shown."""

import calendar
import datetime as dt
import math
from dataclasses import dataclass
from fractions import Fraction
from typing import Final

from ...numbers import int_text
from ...style import plural

DAY: Final = 86_400  # seconds
WEEKDAYS: Final = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')

# Fractions of a second are shown to at most this many decimals (a microsecond, which is as finely as dates
# and times are kept), or to the places setting when that's set. A time rounded to them is marked "≈".
SECONDS_PLACES: Final = 6


@dataclass(frozen=True)
class Number:
    """A plain number, or a duration converted to a unit ("345 minutes")."""

    value: Fraction
    unit: str | None = None  # singular, e.g. "minute"


@dataclass(frozen=True)
class Duration:
    """A length of time, possibly with calendar months (which vary in length) and workdays."""

    seconds: Fraction
    months: int = 0  # calendar months; a year is 12
    workdays: int = 0  # Monday to Friday
    # "7:30" typed without am/pm could be hours:minutes or minutes:seconds. It's taken as hours:minutes,
    # and listed here until something with a definite scale is combined with it, at which point
    # the assumption matters and is announced.
    unconfirmed: tuple[str, ...] = ()
    clock_text: str | None = None  # set for a bare "9:30" as typed, which might be a time of day instead
    in_days: bool = False  # shown as "116 days" rather than as hours and minutes
    span: tuple[dt.datetime, dt.datetime] | None = None  # the moments it was measured between

    @property
    def fixed(self) -> bool:
        """True when it has an exact length in seconds (no months or workdays)."""
        return not self.months and not self.workdays


@dataclass(frozen=True)
class Clock:
    """A time of day."""

    seconds: Fraction  # since midnight: 0 <= seconds < DAY
    day: int = 0  # how many days after (or, if negative, before) the day it started on


@dataclass(frozen=True)
class Date:
    value: dt.date


@dataclass(frozen=True)
class Moment:
    """A date and a time."""

    value: dt.datetime


type Value = Number | Duration | Clock | Date | Moment


def kind(value: Value) -> str:
    """What `value` is, for error messages: "a time of day"."""
    match value:
        case Number(unit=None):
            return 'a number'
        case Number():
            return 'a number of units'
        case Duration():
            return 'a duration'
        case Clock():
            return 'a time of day'
        case Date():
            return 'a date'
        case Moment():
            return 'a date and time'


# ----------------------------------------------------------------------------------------------
# Formatting
# ----------------------------------------------------------------------------------------------


def short_number(value: Fraction, places: int = 4) -> str:
    """`value` with at most `places` decimals: exact ("30.3") or marked as rounded ("≈4.8333")."""
    rounded = round(value, places)
    text = _plain(Fraction(rounded))
    return text if rounded == value else f'≈{text}'


def _plain(value: Fraction) -> str:
    """A Fraction that is a terminating decimal, written out exactly, without an exponent or trailing zeros."""
    if value.denominator == 1:
        return int_text(value.numerator)
    places = 0
    scaled = abs(value)
    while scaled.denominator != 1:
        if places > 1000:  # not a terminating decimal (it can't be, as the callers round first)
            raise ValueError(f'{value} has no exact decimal form')
        scaled *= 10
        places += 1
    digits = int_text(scaled.numerator).rjust(places + 1, '0')
    text = f'{digits[:-places]}.{digits[-places:]}'.rstrip('0').removesuffix('.')
    return f'-{text}' if value < 0 else text


def round_seconds(seconds: Fraction, places: int = SECONDS_PLACES) -> Fraction:
    """`seconds` to `places` decimals, half a unit rounding away from zero (as places does elsewhere)."""
    scale = 10**places
    steps = math.floor(abs(seconds) * scale + Fraction(1, 2))
    return Fraction(-steps if seconds < 0 else steps, scale)


def hms(seconds: Fraction, *, always_seconds: bool = False, places: int = SECONDS_PLACES) -> str:
    """A length of time as H:MM, or H:MM:SS when there are seconds: "30:18", "-0:30", "1:02:03.5". Seconds
    are rounded to `places` decimals first, so 59.9999999 seconds carries into the minutes."""
    seconds = round_seconds(seconds, places)
    sign = '-' if seconds < 0 else ''
    seconds = abs(seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    text = f'{sign}{int(hours)}:{int(minutes):02d}'
    if secs or always_seconds:
        whole = int(secs)
        text += f':{whole:02d}'
        if secs != whole:
            text += _plain(secs - whole).removeprefix('0')
    return text


def clock_text(seconds: Fraction, *, twenty_four: bool = False, places: int = SECONDS_PLACES) -> str:
    """A time of day: "3:15pm", "12:00am", "9:30:15am"; or "15:15" on a 24-hour clock. Seconds are rounded to
    `places` decimals first (a time a hair before midnight rounds to midnight)."""
    seconds = round_seconds(seconds, places) % DAY
    hour, rest = divmod(int(seconds), 3600)
    minute, second = divmod(rest, 60)
    fraction = seconds - int(seconds)
    tail = ''
    if second or fraction:
        tail = f':{second:02d}' + (_plain(fraction).removeprefix('0') if fraction else '')
    if twenty_four:
        return f'{hour}:{minute:02d}{tail}'
    return f'{hour % 12 or 12}:{minute:02d}{tail}{"am" if hour < 12 else "pm"}'


def date_text(value: dt.date) -> str:
    return f'{value.month}/{value.day}/{value.year}'


def moment_text(value: dt.datetime, *, twenty_four: bool = False) -> str:
    seconds = Fraction(value.hour * 3600 + value.minute * 60 + value.second) + Fraction(value.microsecond, 10**6)
    return f'{date_text(value.date())} {clock_text(seconds, twenty_four=twenty_four)}'


def day_offset_text(day: int) -> str:
    """ " (next day)", " (2 days later)", " (previous day)"; nothing for the same day."""
    if day == 0:
        return ''
    if day == 1:
        return ' (next day)'
    if day == -1:
        return ' (previous day)'
    return f' ({abs(day)} days {"later" if day > 0 else "earlier"})'


def weeks_and_days(days: int) -> str:
    weeks, rest = divmod(abs(days), 7)
    parts = [f'{weeks} {plural(weeks, "week")}'] + ([f'{rest} {plural(rest, "day")}'] if rest else [])
    return ('-' if days < 0 else '') + ' '.join(parts)


def calendar_difference(start: dt.date, end: dt.date) -> tuple[int, int, int]:
    """(years, months, days) from `start` to `end` (end >= start), counting whole calendar months first."""
    months = (end.year - start.year) * 12 + end.month - start.month
    if add_months(start, months)[0] > end:
        months -= 1
    days = (end - add_months(start, months)[0]).days
    return months // 12, months % 12, days


def add_months(value: dt.date, months: int) -> tuple[dt.date, bool]:
    """`value` moved by whole calendar months, and whether the day had to be moved back (1/31 + 1 month)."""
    index = value.year * 12 + value.month - 1 + months
    year, month = divmod(index, 12)
    if not dt.MINYEAR <= year <= dt.MAXYEAR:
        raise OverflowError('date out of range')
    last = _days_in_month(year, month + 1)
    return value.replace(year=year, month=month + 1, day=min(value.day, last)), value.day > last


def _days_in_month(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]  # (December 9999 has 31 days, though year 10000 can't be made)


def calendar_text(years: int, months: int, days: int) -> str:
    parts = [(years, 'year'), (months, 'month'), (days, 'day')]
    shown = [f'{count} {plural(count, word)}' for count, word in parts if count]
    return ' '.join(shown) or '0 days'


def whole_days(seconds: Fraction) -> int | None:
    days = seconds / DAY
    return int(days) if days.denominator == 1 else None


def floor_days(seconds: Fraction) -> int:
    return math.floor(seconds / DAY)
