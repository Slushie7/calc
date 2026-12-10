"""Time mode's arithmetic: what adding, subtracting, multiplying and dividing each kind of value means."""

import datetime as dt
from dataclasses import replace
from fractions import Fraction

from ...errors import CalcError
from .context import Context, moment_of, timedelta_of
from .values import (
    DAY,
    Clock,
    Date,
    Duration,
    Moment,
    Number,
    Value,
    add_months,
    clock_text,
    date_text,
    floor_days,
    hms,
    kind,
    moment_text,
    short_number,
    whole_days,
)

# ----------------------------------------------------------------------------------------------
# Operations
# ----------------------------------------------------------------------------------------------


class Operations:
    def __init__(self, context: Context) -> None:
        self.context = context

    # --- assumptions -------------------------------------------------------------------------

    def confirm(self, value: Duration, *, beside_clock: bool = False) -> Duration:
        """`value` with its h:mm reading now mattering: note each bare h:mm it came from."""
        self.context.read_as_hours += value.unconfirmed
        if value.unconfirmed and beside_clock:
            self.context.beside_clock = True
        return replace(value, unconfirmed=(), clock_text=None)

    def as_clock(self, value: Duration) -> Clock:
        """A bare "9:30" taken as a time of day after all (as in "9:30 - 5:00pm")."""
        text = value.clock_text
        if text is None or not 0 <= value.seconds < DAY:
            raise CalcError(f'Expected a time of day, but found {kind(value)}')
        hours = int(value.seconds // 3600)
        if 1 <= hours <= 11:
            self.context.note(f'{text} read as {text}am; add am or pm to be sure')
        return Clock(value.seconds)

    def need_duration(self, value: Value, where: str) -> Duration:
        if not isinstance(value, Duration):
            raise CalcError(f'{where} needs a duration, not {kind(value)}')
        return value

    def fixed(self, value: Duration, where: str) -> Duration:
        if value.months:
            raise CalcError(f"Months and years vary in length, so {where} can't use them: add them to a date")
        if value.workdays:
            raise CalcError(f"Workdays depend on the date, so {where} can't use them: add them to a date")
        return value

    # --- arithmetic --------------------------------------------------------------------------

    def add(self, a: Value, b: Value) -> Value:  # noqa: PLR0911 - one case for each pair of kinds
        match a, b:
            case Number(x, None), Number(y, None):
                return Number(x + y)
            case Duration(), Duration():
                return self.combine(a, b, 1)
            case Clock(), Duration():
                return self._shift_clock(a, b, 1)
            case Duration(), Clock():
                return self._shift_clock(b, a, 1)
            case Date() | Moment(), Duration():
                return self._shift_date(a, b, 1)
            case Duration(), Date() | Moment():
                return self._shift_date(b, a, 1)
            case Date(), Clock(seconds, 0):
                return Moment(moment_of(a) + timedelta_of(seconds))
            case Clock(seconds, 0), Date():
                return Moment(moment_of(b) + timedelta_of(seconds))
        raise CalcError(f"Can't add {kind(a)} and {kind(b)}{_hint(a, b)}")

    def subtract(self, a: Value, b: Value) -> Value:  # noqa: PLR0911 - one case for each pair of kinds
        match a, b:
            case Number(x, None), Number(y, None):
                return Number(x - y)
            case Duration(), Duration():
                return self.combine(a, b, -1)
            case Clock(), Duration():
                return self._shift_clock(a, b, -1)
            case Clock(), Clock():
                return self._clock_difference(a, b)
            case Duration(clock_text=str()), Clock():
                return self._clock_difference(self.as_clock(a), b)
            case Date() | Moment(), Duration():
                return self._shift_date(a, b, -1)
            case Date(), Date():
                days = (a.value - b.value).days
                span = (moment_of(b), moment_of(a))
                return Duration(Fraction(days * DAY), in_days=True, span=span)
            case Date() | Moment(), Date() | Moment():
                self.note_clock_change(moment_of(b), moment_of(a))
                difference = moment_of(a) - moment_of(b)
                seconds = Fraction(difference.days * DAY + difference.seconds) + Fraction(
                    difference.microseconds, 10**6
                )
                return Duration(seconds, in_days=abs(seconds) >= DAY, span=(moment_of(b), moment_of(a)))
        raise CalcError(f"Can't subtract {kind(b)} from {kind(a)}{_hint(a, b)}")

    def multiply(self, a: Value, b: Value) -> Value:
        match a, b:
            case Number(x, None), Number(y, None):
                return Number(x * y)
            case Duration(), Number(y, None):
                return self._scale(a, y)
            case Number(x, None), Duration():
                return self._scale(b, x)
        raise CalcError(
            f"Can't multiply {kind(a)} by {kind(b)}: only a duration or a number can be multiplied by a number"
        )

    def divide(self, a: Value, b: Value) -> Value:
        match a, b:
            case _, Number(0, None) | Duration(seconds=0, months=0, workdays=0):
                raise CalcError('Division by zero')
            case Number(x, None), Number(y, None):
                return Number(x / y)
            case Duration(), Number(y, None):
                return self._scale(a, 1 / y)
            case Duration(), Duration():
                if a.unconfirmed and not b.unconfirmed:
                    a = self.confirm(a)
                elif b.unconfirmed and not a.unconfirmed:
                    b = self.confirm(b)
                a, b = self.fixed(a, 'dividing'), self.fixed(b, 'dividing')
                return Number(a.seconds / b.seconds)
        raise CalcError(f"Can't divide {kind(a)} by {kind(b)}")

    def span(self, a: Value, b: Value) -> Duration:
        """a to b: the time from one time of day to another, taken past midnight when b is earlier,
        or from one date (or date and time) to another."""
        if isinstance(a, Duration) and a.clock_text is not None:
            a = self.as_clock(a)
        if isinstance(b, Duration) and b.clock_text is not None:
            b = self.as_clock(b)
        match a, b:
            case Clock(), Clock():
                seconds = (b.seconds + b.day * DAY) - (a.seconds + a.day * DAY)
                if seconds < 0:
                    seconds += DAY * (floor_days(-seconds) + 1)
                    end = clock_text(b.seconds, twenty_four=self.context.twenty_four)
                    self.context.note(f'overnight: {end} is taken as the next day')
                return Duration(seconds)
            case Date() | Moment(), Date() | Moment():
                result = self.subtract(b, a)
                assert isinstance(result, Duration)
                return result
        raise CalcError(
            f'A range goes from one time of day to another ("9:30am to 5pm") or one date to another, not from'
            f' {kind(a)} to {kind(b)}'
        )

    def in_format(self, value: Value, form: str) -> Duration:
        """A duration to show as h:mm or h:mm:ss only; a plain number is taken as hours (#40)."""
        if isinstance(value, Number) and value.unit is None:
            self.context.note(f'{_plain_number(value.value)} taken as hours')
            value = Duration(value.value * 3600)
        duration = self.fixed(self.confirm(self.need_duration(value, f'"in {form}"')), f'"in {form}"')
        self.context.hm_format = form
        return replace(duration, in_days=False, span=None)

    def negate(self, value: Value) -> Value:
        match value:
            case Number(x, None):
                return Number(-x)
            case Duration():
                return replace(
                    value, seconds=-value.seconds, months=-value.months, workdays=-value.workdays, clock_text=None
                )
        raise CalcError(f"Can't make {kind(value)} negative")

    # --- the cases ---------------------------------------------------------------------------

    def combine(self, a: Duration, b: Duration, sign: int) -> Duration:
        if a.unconfirmed and not b.unconfirmed:
            a = self.confirm(a)
            self.context.beside_unit |= b.clock_text is None  # "9:30 + 2 hours": maybe a time of day was meant
        elif b.unconfirmed and not a.unconfirmed:
            b = self.confirm(b)
            self.context.beside_unit |= a.clock_text is None
        return Duration(
            a.seconds + sign * b.seconds,
            a.months + sign * b.months,
            a.workdays + sign * b.workdays,
            unconfirmed=a.unconfirmed + b.unconfirmed,
            in_days=a.in_days or b.in_days,
        )

    def _scale(self, value: Duration, factor: Fraction) -> Duration:
        if not value.fixed and (factor.denominator != 1):
            raise CalcError('Months, years and workdays can only be multiplied by whole numbers')
        return replace(
            value,
            seconds=value.seconds * factor,
            months=int(value.months * factor),
            workdays=int(value.workdays * factor),
            clock_text=None,
            span=None,
        )

    def _shift_clock(self, clock: Clock, duration: Duration, sign: int) -> Clock:
        duration = self.fixed(self.confirm(duration, beside_clock=True), 'a time of day')
        total = clock.seconds + clock.day * DAY + sign * duration.seconds
        day = floor_days(total)
        return Clock(total - day * DAY, day)

    def _clock_difference(self, a: Clock, b: Clock) -> Duration:
        seconds = (a.seconds + a.day * DAY) - (b.seconds + b.day * DAY)
        if seconds < 0 and a.day == b.day:
            later = clock_text(a.seconds, twenty_four=self.context.twenty_four)
            self.context.note(f'or {hms(seconds + DAY)} if {later} is on the next day')
        return Duration(seconds)

    def _shift_date(self, base: Date | Moment, duration: Duration, sign: int) -> Date | Moment:
        duration = self.confirm(duration)
        moment = moment_of(base)
        try:
            if duration.months:
                date, clamped = add_months(moment.date(), sign * duration.months)
                if clamped:
                    self.context.note(f'{date_text(moment.date())} has no match that month, so the last day was used')
                moment = dt.datetime.combine(date, moment.time())
            if duration.workdays:
                moment = dt.datetime.combine(_add_workdays(moment.date(), sign * duration.workdays), moment.time())
                self.context.note("weekends skipped, but holidays aren't")
            start = moment
            moment += sign * timedelta_of(duration.seconds)
        except OverflowError:
            raise CalcError('That date is out of range (years 1 to 9999)') from None
        if duration.seconds and not (duration.in_days and whole_days(duration.seconds) is not None):
            # (a number of days is a number of calendar days, the same clock time each day)
            self.note_clock_change(start, moment, shifted=True)
        if isinstance(base, Date) and moment.time() == dt.time():
            return Date(moment.date())
        if isinstance(base, Date):
            self.context.note(f'{date_text(base.value)} taken as starting at midnight')
        return Moment(moment)

    def note_clock_change(self, start: dt.datetime, end: dt.datetime, *, shifted: bool = False) -> None:
        """When the clocks change between two local times (daylight saving time starts or ends), say how much
        real time lies between them: times here are clock times, so "since 12:00am" on the day the clocks go back
        says 10:00 at 10am, when 11 hours have passed. shifted: `end` was worked out from `start` ("now + 24
        hours"), so the note is about the result."""
        before, after = self.context.offset(start), self.context.offset(end)
        if before is None or after is None or before == after:
            return
        real = (end - start) + (before - after)
        seconds = Fraction(real.days * DAY + real.seconds) + Fraction(real.microseconds, 10**6)
        change = 'go forward' if after > before else 'go back'
        if shifted:
            when = moment_text(start, twenty_four=self.context.twenty_four)
            self.context.note(
                f'the clocks {change} in between, so that is {hms(abs(seconds))} of real time from {when}'
            )
        else:
            self.context.note(f'the clocks {change} in between, so {hms(abs(seconds))} of real time lies between them')

    def count_workdays(self, duration: Duration) -> Number:
        if duration.span is None:
            raise CalcError('Workdays can only be counted between two dates, as in "12/25 - today in workdays"')
        start, end = duration.span
        first, last = sorted((start.date(), end.date()))
        days = (last - first).days
        weeks, rest = divmod(days, 7)
        count = weeks * 5 + sum(1 for i in range(rest) if (first + dt.timedelta(days=i)).weekday() < 5)
        self.context.note("weekends left out, but holidays aren't; the last day isn't counted")
        return Number(Fraction(count if end >= start else -count), 'workday')


def _add_workdays(date: dt.date, count: int) -> dt.date:
    """`date` moved by `count` weekdays, as in "10 workdays from today" (the start day isn't counted)."""
    step = 1 if count >= 0 else -1
    rest = abs(count)
    if date.weekday() < 5:  # from a weekday, every 5 workdays is exactly a week
        weeks, rest = divmod(rest, 5)
        date += dt.timedelta(weeks=weeks * step)
    while rest:
        date += dt.timedelta(days=step)
        if date.weekday() < 5:
            rest -= 1
    return date


def _plain_number(value: Fraction) -> str:
    return str(value.numerator) if value.denominator == 1 else short_number(value).lstrip('≈')


def _hint(a: Value, b: Value) -> str:
    kinds = {type(a), type(b)}
    if kinds == {Clock}:
        return ': add a duration, such as 5:45 or 5 hours 45 minutes'
    if kinds == {Clock, Moment}:
        return ': for the time until or since a time of day, use "until 5pm" or "since 5pm"'
    if Number in kinds and kinds & {Clock, Duration, Date, Moment}:
        return ': give the number a unit, such as 5 min'
    return ''
