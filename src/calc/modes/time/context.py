"""What one time-mode evaluation collects as it goes, and the small helpers for reading clock and
calendar values that the reader and the operations share."""

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass, field
from fractions import Fraction

from ...errors import CalcError
from ...style import plural
from .values import Date, Moment

type Offset = Callable[[dt.datetime], dt.timedelta | None]


def local_offset(moment: dt.datetime) -> dt.timedelta | None:
    """How far the computer's time zone is from UTC at `moment` (a local date and time), daylight saving time
    included; None where that can't be found out (Windows knows nothing before 1970)."""
    try:
        return moment.astimezone().utcoffset()
    except OverflowError, OSError, ValueError:
        return None


@dataclass
class Context:
    """What one evaluation collects as it goes."""

    now: dt.datetime
    notes: list[str] = field(default_factory=list)
    twenty_four: bool = False
    iso: bool = False  # "in iso": dates shown as 2026-05-16
    hm_format: str | None = None  # "in h:mm" or "in h:mm:ss": a duration shown only that way
    read_as_hours: list[str] = field(default_factory=list)  # bare h:mm values whose reading mattered
    beside_clock: bool = False  # whether one of them met a time of day
    beside_unit: bool = False  # whether one met a duration with a unit ("9:30 + 2 hours": maybe a time of day)
    offset: Offset = local_offset  # the computer's time zone offset at a moment, for daylight saving notes

    def note(self, text: str) -> None:
        if text not in self.notes:
            self.notes.append(text)

    def all_notes(self) -> tuple[str, ...]:
        """The notes, with one line for every h:mm reading that mattered, first."""
        readings = list(dict.fromkeys(self.read_as_hours))
        if not readings:
            return tuple(self.notes)
        if len(readings) == 1:
            hours, minutes, _ = clock_parts(readings[0])
            parts = [
                f'{count} {plural(count, unit)}' for count, unit in ((hours, 'hour'), (minutes, 'minute')) if count
            ]
            line = f'{readings[0]} read as {" ".join(parts) or "0 minutes"}'  # #1: "0:30 read as 30 minutes"
        else:
            line = f'{", ".join(readings[:-1])} and {readings[-1]} read as hours and minutes'
        if self.beside_clock:
            line += "; if it's a time of day, add am or pm" if len(readings) == 1 else ''
        else:
            line += ', not minutes and seconds'
            if self.beside_unit and len(readings) == 1 and 1 <= clock_parts(readings[0])[0] <= 12:
                line += f'; for a time of day, write {readings[0]}am or {readings[0]}pm'
        return (line, *self.notes)


def clock_parts(text: str) -> tuple[int, int, Fraction]:
    parts = text.split(':')
    hours, minutes = int(parts[0]), int(parts[1])
    seconds = Fraction(parts[2]) if len(parts) == 3 else Fraction(0)
    if minutes >= 60 or seconds >= 60:
        raise CalcError(f'"{text}": minutes and seconds go up to 59')
    return hours, minutes, seconds


def full_year(year: int, typed: str, this_year: int) -> tuple[int, str | None]:
    """A year typed with 2 digits ("26") or 4, as a full year, and a note when it's not this century ("99 read
    as 1999"). Two digits are taken as the year within 80 years before this one and 20 after, as most software
    does."""
    if len(typed) == 4:
        return year, None
    if len(typed) != 2:
        raise CalcError(f'Years have 2 or 4 digits, not "{typed}"')
    full = this_year // 100 * 100 + year
    if full > this_year + 20:
        full -= 100
    elif full <= this_year - 80:
        full += 100
    return full, (f'{typed} read as {full}' if full // 100 != this_year // 100 else None)


def hour_on_12h_clock(hour: int, half: str, typed: str) -> int:
    if not 1 <= hour <= 12:
        raise CalcError(f'"{typed}{half}" isn\'t a time: with am or pm, hours go from 1 to 12')
    return hour % 12 + (12 if half == 'pm' else 0)


def make_date(year: int, month: int, day: int, typed: str) -> dt.date:
    try:
        return dt.date(year, month, day)
    except ValueError:
        hint = ''
        if month > 12 and day <= 12:
            hint = f' (dates are month/day/year: did you mean {day}/{month}?)'
        raise CalcError(f'"{typed}" isn\'t a valid date{hint}') from None


def timedelta_of(seconds: Fraction) -> dt.timedelta:
    return dt.timedelta(microseconds=round(seconds * 1_000_000))


def moment_of(value: Date | Moment) -> dt.datetime:
    return value.value if isinstance(value, Moment) else dt.datetime.combine(value.value, dt.time())
