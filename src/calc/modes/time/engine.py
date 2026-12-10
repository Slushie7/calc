"""Time mode's calculator: times of day, durations and dates.

A line is an expression over these kinds of value (see values.py):

    9:30am, 9 pm, noon, midnight              times of day
    5 hours 45 minutes, 5h45m, 1:30, 2:03:04  durations ("1:30" alone could also be a time of day)
    5/16/26, 5/16, May 16, 2026-05-16         dates (month/day/year)
    5/16/26 9:30am, now                       dates with a time
    today, tomorrow, yesterday, ans

combined with + - * / and brackets, then optionally converted: "... in minutes", "... in 24h".
"3 days ago", "90 days from 5/16/26" and "2 weeks before 12/25" work too.

Whenever reading the input needs a guess that could be wrong (9:30 meaning 9:30am rather than
pm, 5:45 being hours and minutes rather than minutes and seconds, 5/16 being this year), the guess
is noted next to the result. Where it can't change the answer (7:30 + 4:51 is 12:21 whichever
units they are), nothing is said.
"""

import datetime as dt
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from fractions import Fraction

from ...display import Request, Shown, show_number
from ...errors import CalcError
from ...settings import Settings
from ...style import plural
from ..base import sum_added, sum_stats_line
from .context import Context, Offset, local_offset
from .parser import Parser
from .tokens import DURATION_UNITS, KEYWORDS, MONTHS, Token, tokenize
from .values import (
    DAY,
    SECONDS_PLACES,
    WEEKDAYS,
    Clock,
    Date,
    Duration,
    Moment,
    Number,
    Value,
    calendar_difference,
    calendar_text,
    clock_text,
    date_text,
    day_offset_text,
    floor_days,
    hms,
    kind,
    moment_text,
    round_seconds,
    short_number,
    weeks_and_days,
    whole_days,
)

__all__ = ['DURATION_UNITS', 'KEYWORDS', 'MONTHS', 'Result', 'TimeEngine', 'tokenize']

# ----------------------------------------------------------------------------------------------
# Results
# ----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Result:
    value: Value
    text: str  # shown
    copy: str  # put on the clipboard
    notes: tuple[str, ...] = ()  # assumptions and warnings, without brackets
    stats: str | None = None  # in sum mode with "sum stats on": the entries' count, mean, min and max


class TimeEngine:
    """Evaluates time-mode lines. `now` is the clock (replaceable, for tests)."""

    def __init__(self, settings: Settings, now: Callable[[], dt.datetime] = dt.datetime.now):
        self.settings = settings
        self.now = now
        self.offset: Offset = local_offset  # the time zone's offset at a moment (replaceable, for tests)
        self.ans: Value | None = None  # the last result, before any "in <unit>" (#5)
        self.last: tuple[Value, Context] | None = None  # the last result as shown, and how (24h, iso, h:mm)
        self.sum_mode = False  # (#36) every line's duration is added to a running total
        self.sum_total = Fraction(0)  # seconds
        self.sum_entries: list[tuple[Fraction, Fraction]] = []  # (seconds, total after it), for "list"

    def evaluate(self, text: str, request: Request | None = None) -> Result | None:
        text = text.strip()
        if not text:
            return None
        if self.sum_mode and re.match(r'^[-+*/]=', text):
            raise CalcError(
                f'In sum mode every line is added to the total, so enter just the duration, not "{text[0]}="'
            )
        left: tuple[str, Value] | None = None
        if m := re.match(r'^([-+*/])=(.*)$', text, flags=re.DOTALL):
            if self.ans is None:
                raise CalcError('There is no previous result to continue from')
            left = (m.group(1), self.ans)  # "+= 1:00 in hours": ans + 1:00, then in hours
            text = m.group(2)
        elif re.match(r'(?:in|to|as)\s', text, flags=re.IGNORECASE) and not self._from_now(text):
            # "in hours": convert the last result (but "in 5 minutes" is 5 minutes from now)
            if self.ans is None:
                raise CalcError('There is no previous result to convert')
            text = f'ans {text}'
        elif text[0] in '+*/':
            raise CalcError(
                f'A line can\'t start with "{text[0]}": to continue from the last result, write "{text[0]}= ..."'
            )
        context = self.context()
        parser = Parser(self.tokenize(text), self, context)
        value, shown = parser.line(left)
        if self.sum_mode:
            return self._add_to_sum(value, context)
        result = self.describe(shown, context, request)
        self.ans = value
        self.last = (shown, context)
        return result

    def context(self) -> Context:
        return Context(self.now().replace(microsecond=0), twenty_four=self.settings.twenty_four, offset=self.offset)

    def tokenize(self, text: str) -> list[Token]:
        """`text` as tokens; with "commas on", numbers can have grouping commas ("1,000 hours")."""
        return tokenize(text, commas=self.settings.commas)

    def _from_now(self, text: str) -> bool:
        """Whether a line starting with "in" is "in 5 minutes" (from now) rather than a conversion."""
        try:
            return Parser(self.tokenize(text), self, self.context()).from_now_follows()
        except CalcError:
            return False

    def read(self, text: str) -> tuple[Value, Context]:
        """The value of an expression, for a command's argument ("info 5/16/26"), changing nothing."""
        context = self.context()
        parser = Parser(self.tokenize(text), self, context)
        value = parser.relative()
        if parser.peek.kind != 'end':
            raise parser.expected('the end of the date')
        return value, context

    # ------------------------------------------------------------------------------------------
    # Sum mode (#36)
    # ------------------------------------------------------------------------------------------

    def toggle_sum(self) -> bool:
        self.sum_mode = not self.sum_mode
        if self.sum_mode:
            self.sum_total = Fraction(0)
            self.sum_entries = []
        return self.sum_mode

    def _add_to_sum(self, value: Value, context: Context) -> Result:
        if not isinstance(value, Duration):
            raise CalcError(
                f'In sum mode only durations can be added up, not {kind(value)}'
                ' (for the time between two times of day, enter a range such as "9:30am to 5pm")'
            )
        if not value.fixed:
            raise CalcError("In sum mode months, years and workdays can't be added up, as they vary in length")
        seconds = value.seconds
        self.sum_total += seconds
        self.sum_entries = [*self.sum_entries, (seconds, self.sum_total)]
        self.ans = value
        self.last = (Duration(self.sum_total), context)
        total = hms(self.sum_total)
        text = sum_added(hms(abs(seconds)), negative=seconds < 0, total=self.total_text(), styled=False)
        return Result(Duration(self.sum_total), text, total, context.all_notes(), self.stats_text())

    def stats_text(self) -> str | None:
        """The sum's count, mean, min and max, when "sum stats" is on and there are entries."""
        if not self.settings.sum_stats or not self.sum_entries:
            return None
        amounts = [seconds for seconds, _ in self.sum_entries]
        mean = self.sum_total / len(amounts)
        return sum_stats_line(len(amounts), hms(mean), hms(min(amounts)), hms(max(amounts)))

    def total_text(self) -> str:
        """The running total: "30:18 (30.3 hours)"."""
        return f'{hms(self.sum_total)} ({self._hours(self.sum_total)})'

    def snapshot(self) -> object:
        """Everything a line can change, for undo."""
        return (self.ans, self.last, self.sum_mode, self.sum_total, self.sum_entries)

    def restore(self, state: object) -> None:
        assert isinstance(state, tuple)
        self.ans, self.last, self.sum_mode, self.sum_total, self.sum_entries = state

    def redisplay(self, request: Request) -> Result:
        """The last result again, shown as `request` asks."""
        if self.last is None:
            raise CalcError(f'There is no result to show {request}')
        value, before = self.last
        context = Context(
            before.now, twenty_four=before.twenty_four, iso=before.iso, hm_format=before.hm_format, offset=self.offset
        )
        return self.describe(value, context, request)

    @property
    def seconds_places(self) -> int:
        """How many decimals of a second are shown: the places setting, or else SECONDS_PLACES."""
        return SECONDS_PLACES if self.settings.places is None else self.settings.places

    def _rounded(self, seconds: Fraction) -> str:
        """'≈' when showing `seconds` rounds them, else ''."""
        return '' if round_seconds(seconds, self.seconds_places) == seconds else '≈'

    # ------------------------------------------------------------------------------------------
    # Showing results
    # ------------------------------------------------------------------------------------------

    def describe(self, value: Value, context: Context, request: Request | None = None) -> Result:
        notes = context.all_notes()
        if request is not None and request.kind != 'dec' and not isinstance(value, (Number, Duration)):
            raise CalcError(f'Only numbers and durations can be shown {request}, not {kind(value)}')
        match value:
            case Number(number, unit):
                number_shown = self.number(number, request)
                shown = number_shown.display
                notes += (number_shown.note,) if number_shown.note else ()
                text = f'{shown} {_unit_shown(number_shown.text, unit)}' if unit else shown
                return Result(value, text, number_shown.text, notes)  # (copied without the "≈")
            case Clock(seconds, day):
                shown = clock_text(seconds, twenty_four=context.twenty_four, places=self.seconds_places)
                return Result(value, self._rounded(seconds) + shown + day_offset_text(day), shown, notes)
            case Date(date):
                shown = date.isoformat() if context.iso else date_text(date)
                return Result(value, f'{shown} ({WEEKDAYS[date.weekday()]})', shown, notes)
            case Moment(moment):
                shown = _iso_moment(moment) if context.iso else moment_text(moment, twenty_four=context.twenty_four)
                return Result(value, f'{shown} ({WEEKDAYS[moment.weekday()]})', shown, notes)
            case Duration():
                return self._describe_duration(value, context, request, notes)

    def _describe_duration(
        self, value: Duration, context: Context, request: Request | None, notes: tuple[str, ...]
    ) -> Result:
        if request is not None and request.kind != 'dec':
            if not value.fixed:
                why = 'Months vary in length' if value.months else 'Workdays depend on the date'
                raise CalcError(f"{why}, so {self._duration_text(value)[0]} can't be shown {request}")
            if request.kind != 'fraction':
                raise CalcError(f'Only numbers can be shown {request}, not a duration')
            hours = self.number(value.seconds / 3600, request)
            notes += (hours.note,) if hours.note else ()
            return Result(value, f'{hours.display} {_unit_shown(hours.text, "hour")}', hours.text, notes)
        if context.hm_format is not None:  # "in h:mm", "in h:mm:ss"
            seconds = value.seconds
            if context.hm_format == 'h:mm' and seconds % 60:
                # to the nearest minute, half a minute rounding away from zero, as places rounds
                minutes = math.floor(abs(seconds) / 60 + Fraction(1, 2))
                rounded = hms(Fraction(minutes * 60 if seconds > 0 else -minutes * 60))
                return Result(value, f'≈{rounded}', rounded, notes)
            shown = hms(seconds, always_seconds=context.hm_format == 'h:mm:ss', places=self.seconds_places)
            return Result(value, self._rounded(seconds) + shown, shown, notes)
        shown, extra = self._duration_text(value)
        rounded = self._rounded(value.seconds)
        return Result(value, rounded + shown + (f' ({extra})' if extra else ''), shown, notes)

    def number(self, value: Fraction, request: Request | None = None) -> Shown:
        """A plain number, rounded once to the precision (or places) setting."""
        return show_number(value, self.settings, request=request, use_format=False, mixed=True)

    def format(self, value: Fraction) -> str:
        """A plain number as text."""
        return self.number(value).display

    def _hours(self, seconds: Fraction) -> str:
        """Decimal hours for a note: "30.3 hours", "≈4.8333 hours", or with the places setting, "30.30 hours"."""
        return self._decimal_text(seconds / 3600) + ' hours'

    def _decimal_text(self, value: Fraction) -> str:
        return short_number(value) if self.settings.places is None else self.format(value)

    def _duration_text(self, value: Duration) -> tuple[str, str]:  # noqa: PLR0911 - one return per form
        """A duration as shown, and a second way of putting it (or '')."""
        if not value.fixed:
            # each part with its sign: "1 month 5 days", "-1 month 5 days" (all of it negative), or, when the
            # signs differ, "1 month - 5 days" and "-1 year + 3 workdays"
            parts: list[tuple[bool, str]] = []  # (negative, the part without its sign)
            years, months = divmod(abs(value.months), 12)
            parts += [(value.months < 0, f'{years} {plural(years, "year")}')] if years else []
            parts += [(value.months < 0, f'{months} {plural(months, "month")}')] if months else []
            if value.workdays:
                parts.append((value.workdays < 0, f'{abs(value.workdays)} {plural(value.workdays, "workday")}'))
            if value.seconds:
                fixed = replace(value, seconds=abs(value.seconds), months=0, workdays=0, span=None)
                parts.append((value.seconds < 0, self._duration_text(fixed)[0]))
            if len({negative for negative, _ in parts}) == 1:
                return ('-' if parts[0][0] else '') + ' '.join(text for _, text in parts), ''
            text = ('-' if parts[0][0] else '') + parts[0][1]
            for negative, part in parts[1:]:
                text += (' - ' if negative else ' + ') + part
            return text, ''

        seconds = value.seconds
        days = whole_days(seconds)
        if value.in_days and days is not None:
            extra = []
            if abs(days) >= 7:
                extra.append(weeks_and_days(days))
            if value.span is not None:
                start, end = sorted(value.span)
                years, months, leftover = calendar_difference(start.date(), end.date())
                if years or months:
                    extra.append(('-' if days < 0 else '') + calendar_text(years, months, leftover))
            return f'{days} {plural(days, "day")}', '; '.join(extra)
        hours_text = self._hours(seconds)
        places = self.seconds_places
        if value.in_days and abs(seconds) >= DAY:
            sign = '-' if seconds < 0 else ''
            whole = floor_days(abs(seconds))
            rest = abs(seconds) - whole * DAY
            return f'{sign}{whole} {plural(whole, "day")} {hms(rest, places=places)}', hours_text
        if seconds % 3600 == 0:
            return hms(seconds, places=places), ''
        if abs(seconds) < 3600:
            minutes = seconds / 60
            return hms(seconds, places=places), f'{self._decimal_text(minutes)} {plural(minutes, "minute")}'
        return hms(seconds, places=places), hours_text


def _iso_moment(moment: dt.datetime) -> str:
    """2026-05-16T09:30, with seconds only when there are some."""
    return moment.isoformat(timespec='minutes' if not moment.second and not moment.microsecond else 'auto')


def _unit_shown(number: str, unit: str) -> str:
    """The unit after a number as shown: "1 hour" (and "≈1 hour" for 0.99999), "1.5 hours", "1.00 hours"."""
    return unit if number.removeprefix('-') == '1' else unit + 's'
