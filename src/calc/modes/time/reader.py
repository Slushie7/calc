"""Time mode's tokens, read one at a time: the token helpers, and the literals (amounts, durations,
times of day, dates) that the grammar in parser.py is built from."""

import datetime as dt
import re
from fractions import Fraction
from typing import TYPE_CHECKING

from ...errors import CalcError
from ...numbers import parse_number
from .context import Context, clock_parts, full_year, hour_on_12h_clock, make_date, timedelta_of
from .operations import Operations
from .tokens import (
    DURATION_UNITS,
    MONTH_NAMES,
    MONTH_UNITS,
    MONTHS,
    SECOND_UNITS,
    Token,
)
from .values import (
    Clock,
    Date,
    Duration,
    Moment,
    Value,
)

if TYPE_CHECKING:
    from .engine import TimeEngine

# ----------------------------------------------------------------------------------------------
# Reading tokens and literals
# ----------------------------------------------------------------------------------------------


class Reader:
    """The tokens of one line, and how to read each kind of literal from them."""

    def __init__(self, tokens: list[Token], engine: TimeEngine, context: Context) -> None:
        self.tokens = tokens
        self.index = 0
        self.engine = engine
        self.context = context
        self.ops = Operations(context)

    # --- token helpers -----------------------------------------------------------------------

    @property
    def peek(self) -> Token:
        return self.tokens[self.index]

    def ahead(self, offset: int) -> Token:
        return self.tokens[min(self.index + offset, len(self.tokens) - 1)]

    def take(self) -> Token:
        token = self.tokens[self.index]
        self.index += 1
        return token

    def at_word(self, *words: str) -> bool:
        return self.peek.word in words

    def at_op(self, *ops: str) -> bool:
        return self.peek.kind == 'op' and self.peek.text in ops

    def expected(self, what: str) -> CalcError:
        """The error for finding something other than `what` next."""
        token = self.peek
        found = 'the end of the line' if token.kind == 'end' else f'"{token.text}"'
        return CalcError(f'Expected {what}, but found {found}')

    # --- literals ----------------------------------------------------------------------------

    def amount_length(self, offset: int = 0) -> int:
        """How many tokens, from `offset` on, make an amount that a duration unit follows: 1 for "5 hours"
        or "1/2 hour", 2 for "1 1/2 hours" or "half an hour"; 0 when no amount and unit are there (#3).

        So "1/2" on its own is still a date (January 2), and is a fraction only with a unit after it."""
        token = self.ahead(offset)
        if token.kind == 'number':
            length = 2 if self.ahead(offset + 1).fraction else 1
        elif token.fraction:
            length = 1
        elif token.word == 'half':
            length = 2 if self.ahead(offset + 1).word in ('a', 'an') else 1
        else:
            return 0
        unit = self.ahead(offset + length)
        return length if unit.word in DURATION_UNITS or is_two_word_unit(unit, self.ahead(offset + length + 1)) else 0

    def amount(self, length: int) -> tuple[Fraction, str]:
        """The amount that amount_length() found, and how it was typed."""
        tokens = [self.take() for _ in range(length)]
        if tokens[0].word == 'half':
            return Fraction(1, 2), ' '.join(token.text for token in tokens)
        typed = ' '.join(token.text for token in tokens)
        return parse_number(typed), typed

    def duration(self) -> Duration:
        """One or more "<amount> <unit>" pairs: "5 hours 45 minutes", "1d 2h", "2 weeks and 3 days",
        "1 1/2 hours". A bare number after hours is minutes, and after minutes seconds: "1 hour 30"."""
        total = Duration(Fraction(0))
        last: str | None = None
        while length := self.amount_length():
            amount, typed = self.amount(length)
            unit = self.take().word
            if unit in ('business', 'work'):
                self.take()  # "days"
                unit = 'workdays'
            total = self.ops.combine(total, unit_duration(amount, unit, f'{typed} {unit}'), 1)
            last = unit
            if self.at_word('and') and self.amount_length(1):
                self.take()
        implied = {3600: 'minutes', 60: 'seconds'}.get(int(SECOND_UNITS[last][0])) if last in SECOND_UNITS else None
        if implied is not None and self.peek.kind == 'number' and self.ahead(1).ends_amount:
            amount = parse_number(self.take().text)
            total = self.ops.combine(total, unit_duration(amount, implied, f'{amount} {implied}'), 1)
        return total

    def clock_or_duration(self, token: Token) -> Value:
        hours, minutes, seconds = clock_parts(token.text)
        if token.half is not None:
            hour = hour_on_12h_clock(hours, token.half, token.text)
            return Clock(hour * 3600 + minutes * 60 + seconds)
        total = hours * 3600 + minutes * 60 + seconds
        three_parts = token.text.count(':') == 2  # h:mm:ss can't be anything else
        return Duration(total, unconfirmed=() if three_parts else (token.text,), clock_text=token.text)

    def numeric_date(self, token: Token) -> dt.date:
        if token.kind == 'iso':
            year, month, day = (int(part) for part in token.text.split('-'))
            return make_date(year, month, day, token.text)
        parts = [int(part) for part in token.text.split('/')]
        month, day = parts[0], parts[1]
        if len(parts) == 2:
            year = self.context.now.year
            self.context.note(f'{token.text} read as {month}/{day}/{year}')
        else:
            year = self._full_year(parts[2], token.text.split('/')[2])
        return make_date(year, month, day, token.text)

    def month_name_date(self) -> dt.date:
        """ "May 16", "May 16, 2026", "16 May 2026", "Sept. 3"."""
        if self.peek.kind == 'number':
            day_token = self.take()
            month = MONTHS[self.take().word]
        else:
            month = MONTHS[self.take().word]
            if self.peek.kind != 'number':
                raise self.expected('a day after the month')
            day_token = self.take()
        if not day_token.text.isdigit():
            raise CalcError(f'"{day_token.text}" isn\'t a day of the month')
        day = int(day_token.text)
        if self.at_op(','):
            self.take()
        if self.peek.kind == 'number' and re.fullmatch(r'\d{4}', self.peek.text):
            year = int(self.take().text)
        else:
            year = self.context.now.year
            self.context.note(f'{MONTH_NAMES[month - 1]} {day} read as {month}/{day}/{year}')
        return make_date(year, month, day, f'{month}/{day}/{year}')

    def _full_year(self, year: int, typed: str) -> int:
        full, note = full_year(year, typed, self.context.now.year)
        if note is not None:
            self.context.note(note)
        return full

    def with_time(self, date: Date) -> Value:
        """A date, and the time after it if there is one: "5/16/26 9:30am", "today at noon"."""
        start = self.index
        if self.at_word('at', 'on'):
            self.take()
        token = self.peek
        time: Fraction | None = None
        if token.kind == 'clock' and (token.half is not None or self.ahead(1).word not in DURATION_UNITS):
            self.take()
            hours, minutes, seconds = clock_parts(token.text)
            if token.half is not None:
                hours = hour_on_12h_clock(hours, token.half, token.text)
            else:
                if hours >= 24:
                    raise CalcError(f'"{token.text}" isn\'t a time of day')
                if 1 <= hours <= 11:
                    self.context.note(f'{token.text} read as {token.text}am; add am or pm to be sure')
            time = hours * 3600 + minutes * 60 + seconds
        elif token.kind == 'hour':
            self.take()
            time = Fraction(hour_on_12h_clock(int(token.text), token.half or 'am', token.text) * 3600)
        elif token.word in ('noon', 'midnight'):
            self.take()
            time = Fraction(12 * 3600 if token.word == 'noon' else 0)
        if time is None:
            self.index = start
            return date
        moment = dt.datetime.combine(date.value, dt.time()) + timedelta_of(time)
        return Moment(moment)


def is_two_word_unit(first: Token, second: Token) -> bool:
    return first.word in ('business', 'work') and second.word in ('day', 'days')


def unit_duration(amount: Fraction, unit: str, typed: str) -> Duration:
    if unit in SECOND_UNITS:
        seconds, in_days = SECOND_UNITS[unit]
        return Duration(amount * seconds, in_days=in_days)
    if amount.denominator != 1:
        raise CalcError(f'"{typed}": months, years and workdays have to be whole numbers')
    if unit in MONTH_UNITS:
        return Duration(Fraction(0), months=int(amount) * MONTH_UNITS[unit], in_days=True)
    return Duration(Fraction(0), workdays=int(amount), in_days=True)
