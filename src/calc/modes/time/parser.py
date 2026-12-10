"""Time mode's grammar: reading a line's tokens and working it out as it goes."""

import datetime as dt
from fractions import Fraction

from ...errors import CalcError
from ...numbers import parse_number
from .context import hour_on_12h_clock
from .reader import Reader
from .tokens import (
    CONVERSIONS,
    DURATION_UNITS,
    FORMAT_WORDS,
    MONTH_UNITS,
    MONTHS,
    WORKDAY_UNITS,
)
from .values import (
    DAY,
    Clock,
    Date,
    Duration,
    Moment,
    Number,
    Value,
    clock_text,
    kind,
    whole_days,
)

# ----------------------------------------------------------------------------------------------
# Parsing and evaluation
# ----------------------------------------------------------------------------------------------


class Parser(Reader):
    """Recursive descent over the tokens, evaluating as it goes."""

    # --- grammar -----------------------------------------------------------------------------

    def line(self, left: tuple[str, Value] | None = None) -> tuple[Value, Value]:
        """The line's value, and that value as it's to be shown (converted by "in <unit>", if it ends so).

        left: for "+= 1:00 in hours", the operator and the last result it applies to; the conversion at the end
        then applies to the whole, ans + 1:00."""
        value = self.relative()
        if left is not None:
            symbol, before = left
            operations = {
                '+': self.ops.add,
                '-': self.ops.subtract,
                '*': self.ops.multiply,
                '/': self.ops.divide,
            }
            value = operations[symbol](before, value)
        shown = value
        if self.at_word('in', 'to', 'as'):
            self.take()
            shown = self.conversion(value)
        if self.peek.kind != 'end':
            raise self.expected('an operator (+ - * /) or "in <unit>"')
        return value, shown

    def relative(self) -> Value:
        """<sum> [ago | from <sum> | after <sum> | before <sum>]"""
        value = self.sum()
        if self.at_word('ago'):
            self.take()
            duration = self.ops.need_duration(value, '"ago"')
            today = Date(self.context.now.date())
            start: Value = today if duration.in_days and whole_days(duration.seconds) is not None else self._now()
            return self.ops.subtract(start, duration)
        if self.at_word('from', 'after', 'before'):
            word = self.take().word
            duration = self.ops.need_duration(value, f'"{word}"')
            base = self.sum()
            return self.ops.subtract(base, duration) if word == 'before' else self.ops.add(base, duration)
        return value

    def sum(self) -> Value:
        value = self.range()
        while self.at_op('+', '-'):
            symbol = self.take().text
            right = self.range()
            value = self.ops.add(value, right) if symbol == '+' else self.ops.subtract(value, right)
        return value

    def range(self) -> Value:
        """<term> [to <term>]: "9:30am to 5pm" is the time between (#4). It binds tighter than + and -, so
        "9am to 12pm + 1pm to 5pm" adds two ranges. "to <unit>" is a conversion, left for line()."""
        value = self.term()
        if self.at_word('to') and not self.conversion_follows():
            self.take()
            value = self.ops.span(value, self.term())
        return value

    def from_now_follows(self) -> bool:
        """Whether the "in" at the current token starts "in 5 minutes" (5 minutes from now). "in 24 hours" is
        that too, unless the last result was a time of day, which it would show on a 24-hour clock."""
        if not self.at_word('in') or not self.amount_length(1):
            return False
        return not self.conversion_follows() or not isinstance(self.engine.ans, (Clock, Moment))

    def conversion_follows(self) -> bool:
        """Whether the "in" or "to" at the current token starts a conversion ("to minutes", "in 24h")."""
        token = self.ahead(1)
        if token.kind == 'format' or token.word in FORMAT_WORDS:
            return True
        if token.word in CONVERSIONS or token.word in MONTH_UNITS or token.word in WORKDAY_UNITS:
            return True
        if token.kind == 'number' and token.text in ('12', '24'):
            after = self.ahead(3) if self.ahead(2).text == '-' else self.ahead(2)
            return after.word in ('h', 'hr', 'hour', 'hours')
        return False

    def term(self) -> Value:
        value = self.unary()
        while self.at_op('*', '/'):
            symbol = self.take().text
            right = self.unary()
            value = self.ops.multiply(value, right) if symbol == '*' else self.ops.divide(value, right)
        return value

    def unary(self) -> Value:
        if self.at_op('-'):
            self.take()
            return self.ops.negate(self.unary())
        if self.at_op('+'):
            self.take()
            return self.unary()
        return self.primary()

    def primary(self) -> Value:  # noqa: PLR0911, PLR0912 - one branch for each kind of literal
        token = self.peek
        if self.amount_length():  # "5 hours", "1 1/2 hours", "1/2 hour", "half an hour"
            return self.duration()
        if self.from_now_follows():  # "in 5 minutes", "in 3 days"
            self.take()
            duration = self.duration()
            today = Date(self.context.now.date())
            whole = duration.in_days and whole_days(duration.seconds) is not None
            return self.ops.add(today if whole else self._now(), duration)
        if token.kind == 'ratio':  # "100/3": a fraction that can't be a date
            self.take()
            return Number(parse_number(token.text))
        if token.word in ('until', 'since'):
            return self.until_or_since()
        if self.ahead(1).word in ('until', 'since') and (token.word in CONVERSIONS or token.word in WORKDAY_UNITS):
            unit = self.take().word  # "days until 12/25"
            return self.convert_to(self.until_or_since(), unit)
        if self.at_op('('):
            self.take()
            value = self.relative()
            if not self.at_op(')'):
                raise self.expected('")"')
            self.take()
            return value
        if token.kind in ('date', 'iso'):
            self.take()
            return self.with_time(Date(self.numeric_date(token)))
        if token.kind == 'clock':
            self.take()
            return self.clock_or_duration(token)
        if token.kind == 'hour':
            self.take()
            return Clock(Fraction(hour_on_12h_clock(int(token.text), token.half or 'am', token.text) * 3600))
        if token.kind == 'word':
            if token.word in MONTHS:
                return self.with_time(Date(self.month_name_date()))
            return self.keyword()
        if token.kind == 'number':
            if self.ahead(1).word in MONTHS:  # "16 May 2026"
                return self.with_time(Date(self.month_name_date()))
            self.take()
            return Number(parse_number(token.text))
        raise self.expected('a time, a date, a duration or a number')

    def keyword(self) -> Value:
        word = self.take().word
        now = self.context.now
        match word:
            case 'now':
                return self._now()
            case 'today' | 'tomorrow' | 'yesterday':
                offset = {'today': 0, 'tomorrow': 1, 'yesterday': -1}[word]
                return self.with_time(Date(now.date() + dt.timedelta(days=offset)))
            case 'noon':
                return Clock(Fraction(12 * 3600))
            case 'midnight':
                return Clock(Fraction(0))
            case 'ans':
                if self.engine.ans is None:
                    raise CalcError('There is no previous result yet')
                return self.engine.ans
        self.index -= 1
        if word in DURATION_UNITS:
            raise self.expected(f'a number before "{self.peek.text}"')
        raise CalcError(f'Unknown word "{self.peek.text}": enter "help" to see what time mode understands')

    def _now(self) -> Moment:
        return Moment(self.context.now)

    # --- until and since (#30) ---------------------------------------------------------------

    def until_or_since(self) -> Duration:
        """until X / since X: the time from now to X, or from X to now. X is a date or a time of day."""
        word = self.take().word
        target = self.primary()
        if isinstance(target, Duration) and target.clock_text is not None:
            target = self.ops.as_clock(target)  # "until 5:00"
        now = self.context.now
        match target:
            case Date():
                today = Date(now.date())
                result = self.ops.subtract(target, today) if word == 'until' else self.ops.subtract(today, target)
            case Moment():
                moment = Moment(now)
                result = self.ops.subtract(target, moment) if word == 'until' else self.ops.subtract(moment, target)
            case Clock(seconds, 0):
                now_seconds = Fraction(now.hour * 3600 + now.minute * 60 + now.second)
                difference = seconds - now_seconds if word == 'until' else now_seconds - seconds
                if difference < 0:
                    difference += DAY
                    shown = clock_text(seconds, twenty_four=self.context.twenty_four)
                    when = (
                        "it's passed today, so tomorrow's"
                        if word == 'until'
                        else "it's still to come today, so yesterday's"
                    )
                    self.context.note(f'{shown}: {when}')
                result = Duration(difference)
                offset = dt.timedelta(seconds=float(difference))
                start, end = (now, now + offset) if word == 'until' else (now - offset, now)
                self.ops.note_clock_change(start, end)
            case _:
                raise CalcError(f'"{word}" needs a date or a time of day, not {kind(target)}')
        assert isinstance(result, Duration)
        return result

    # --- conversions -------------------------------------------------------------------------

    def conversion(self, value: Value) -> Value:
        """ "in minutes", "in hours", "in workdays", "in 24h", "in 12h", "in iso", "in h:mm"."""
        token = self.peek
        if token.kind == 'number' and token.text in ('12', '24'):
            self.take()
            if self.at_op('-'):
                self.take()
            if not self.at_word('h', 'hr', 'hour', 'hours'):
                raise self.expected('"h" (as in "in 24h")')
            self.take()
            if not isinstance(value, (Clock, Moment)):
                raise CalcError(f'Only a time of day can be shown on a 12- or 24-hour clock, not {kind(value)}')
            self.context.twenty_four = token.text == '24'
            return value
        if token.kind == 'format':  # "in h:mm" (#40)
            self.take()
            return self.ops.in_format(value, token.text)
        if token.word == 'iso':  # (#39)
            self.take()
            if not isinstance(value, (Date, Moment)):
                raise CalcError(f'Only a date can be shown as an ISO date, not {kind(value)}')
            self.context.iso = True
            return value
        if token.kind != 'word':
            raise self.expected('a unit, e.g. "in minutes"')
        return self.convert_to(value, self.take().word)

    def convert_to(self, value: Value, unit: str) -> Value:
        """`value`, a duration, in `unit`: a number of minutes, hours, workdays, ..."""
        duration = self.ops.need_duration(value, f'"in {unit}"')
        if unit in WORKDAY_UNITS:
            return self.ops.count_workdays(duration)
        if unit in MONTH_UNITS:
            if duration.seconds or duration.workdays:
                raise CalcError('Months vary in length, so only a number of months and years can be shown in them')
            return Number(Fraction(duration.months, MONTH_UNITS[unit]), 'month' if MONTH_UNITS[unit] == 1 else 'year')
        if unit not in CONVERSIONS:
            raise CalcError(
                f'Unknown unit "{unit}": use seconds, minutes, hours, days, weeks or workdays, or iso, h:mm or 24h'
            )
        duration = self.ops.fixed(self.ops.confirm(duration), f'"in {unit}"')
        name, seconds = CONVERSIONS[unit]
        return Number(duration.seconds / seconds, name)
