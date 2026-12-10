"""Time mode: arithmetic with times of day, durations and dates."""

import copy
import datetime as dt
import re
from collections.abc import Callable, Sequence
from fractions import Fraction
from typing import ClassVar, Final

from ... import style
from ...commands import Command
from ...completion import Suggestion, matching
from ...display import Request, raw_text
from ...errors import CalcError
from ...lexing import Fragments
from ...settings import DEFAULT_PRECISION, TIME, Settings, show_places
from ...style import strip_ansi
from ..base import (
    SUM_COMMAND_USAGE,
    Mode,
    Output,
    is_sum_stats,
    sum_list,
    sum_status,
    sum_toggled,
)
from .dates import age_lines, calendar_request, info_lines, month_lines, year_lines
from .engine import DURATION_UNITS, KEYWORDS, MONTHS, Result, TimeEngine
from .lexer import highlight_time
from .values import WEEKDAYS, Date, Moment, Number, clock_text, date_text, hms, kind

# (input, result, comment) for the help; every one is checked by the tests
EXAMPLES: Final = (
    ('9:30am + 5 hours 45 minutes', '3:15pm', ''),
    ('9:30 am - 5:45', '3:45am', '5:45 is taken as hours and minutes, and the result says so'),
    ('7:30 + 4:51 + 8:56 + 9:01', '30:18 (30.3 hours)', 'durations, added up'),
    ('7:30 + 4:51 in hours', '12.35 hours', ''),
    ('10pm + 9:15', '7:15am (next day)', ''),
    ('5:00pm - 9:30am', '7:30 (7.5 hours)', 'the time between two times of day'),
    ('5/16/26 - 1/20/26', '116 days (16 weeks 4 days; 3 months 26 days)', 'dates are month/day/year'),
    ('1/31/26 + 1 month', '2/28/2026 (Saturday)', 'calendar months, ending at the end of February'),
    ('5/16/26 + 10 workdays', '5/29/2026 (Friday)', 'weekends are skipped'),
    ('90 days from 5/16/26', '8/14/2026 (Friday)', ''),
    ('5/16/26 9:30am + 36 hours', '5/17/2026 9:30pm (Sunday)', ''),
    ('2:30 * 3', '7:30 (7.5 hours)', ''),
    ('8:00 / 0:20', '24', 'how many 20 minutes in 8 hours'),
    ('1 1/2 hours + 1 hour 30', '3:00', 'mixed numbers; a bare number after hours is minutes'),
    ('9:30am to 5pm', '7:30 (7.5 hours)', 'the time between two times'),
    ('10pm to 6am', '8:00', 'past midnight, with a note saying so'),
    ('9am to 12:30pm + 1:15pm to 5:45pm', '8:00', 'two shifts'),
    ('7.75 in h:mm', '7:45', 'a number is taken as hours'),
    ('5/16/26 9:30am in iso', '2026-05-16T09:30 (Saturday)', ''),
)


class TimeMode(Mode):
    name: ClassVar[str] = 'time'
    title: ClassVar[str] = 'Time and Date Calculator'
    summary: ClassVar[str] = 'adds and subtracts times of day, durations and dates'
    settings_group: ClassVar[str | None] = TIME
    extra_settings: ClassVar[tuple[str, ...]] = ('commas', 'prec')  # they shape numbers here too

    def __init__(self, settings: Settings, now: Callable[[], dt.datetime] = dt.datetime.now) -> None:
        super().__init__(settings)
        self.engine = TimeEngine(settings, now)

    @property
    def prompt(self) -> str:
        return 'time sum >>> ' if self.engine.sum_mode else 'time >>> '

    def commands(self) -> Sequence[Command]:
        return (
            Command(
                ('sum',),
                'turn sum mode (a running total of durations) on or off; "sum stats on|off": show its count,'
                ' mean, min and max',
                self._toggle_sum,
                SUM_COMMAND_USAGE,
                takes=is_sum_stats,
            ),
            Command(('list',), "list the sum's entries, with the running total after each", self._list),
            Command(('info',), 'facts about a date: weekday, day of the year, ISO week, ...', self._info, '[date]'),
            Command(
                ('age',), 'how old someone born on a date is, and their next birthday', self._age, 'DATE [on DATE]'
            ),
            Command(('cal',), 'show a month (or a whole year) as a calendar', self._cal, '[month] [year]'),
        )

    # --- the prompt (#56-#58) ----------------------------------------------------------------

    def status_items(self) -> list[str]:
        now = self.engine.now()
        weekday = WEEKDAYS[now.weekday()][:3]
        clock = Fraction(now.hour * 3600 + now.minute * 60)
        items = [f'{weekday} {date_text(now.date())} {clock_text(clock, twenty_four=self.settings.twenty_four)}']
        if self.settings.twenty_four:
            items.append('24-hour clock')
        if self.settings.places is not None:
            items.append(f'places {show_places(self.settings)}')
        if self.settings.precision != DEFAULT_PRECISION:
            items.append(f'prec {self.settings.precision}')
        if self.settings.commas:
            items.append('commas')
        if self.engine.sum_mode:
            items.append(f'sum {hms(self.engine.sum_total)}')
        return items

    def preview(self, text: str, request: Request | None = None) -> str | None:
        clone = copy.copy(self)
        clone.engine = copy.copy(self.engine)
        output = (
            clone.redisplay(request) if request is not None and not text.strip() else clone.evaluate(text, request)
        )
        if output is None:
            return None
        lines = strip_ansi(output.text).splitlines()
        if self.engine.sum_mode and len(lines) > 1 and lines[0].startswith(('Added', 'Subtracted')):
            return lines[1]  # "Total: 15:11 (15.18 hours)", after "Added 7:41 to the total"
        return '= ' + lines[0]

    def highlight(self, text: str) -> Fragments:
        return highlight_time(text)

    # --- commands ----------------------------------------------------------------------------

    def _toggle_sum(self, argument: str) -> None:
        if self.sum_stats_command(argument):
            return
        stats = self.engine.stats_text()  # the finished sum's, before toggle_sum starts a new one
        enabled = self.engine.toggle_sum()
        print(sum_toggled(enabled, 'duration', self.engine.total_text()))
        if not enabled:
            if stats is not None:
                print(stats)
            self.last_copy = hms(self.engine.sum_total)

    def _list(self, _argument: str) -> None:
        entries = [(hms(seconds), hms(total)) for seconds, total in self.engine.sum_entries]
        print(sum_list(entries, sum_mode=self.engine.sum_mode))
        stats = self.engine.stats_text()
        if stats is not None:
            print(stats)

    def _date(self, text: str, command: str, notes: list[str]) -> dt.date:
        """The date an argument gives ("5/16/26", "today + 30 days"). Any guess made reading it ("5/16
        read as 5/16/2026") is added to `notes`."""
        value, context = self.engine.read(text)
        notes += [note for note in context.all_notes() if note not in notes]
        match value:
            case Date(date):
                return date
            case Moment(moment):
                return moment.date()
        raise CalcError(f'"{command}" needs a date, not {kind(value)}')

    def _today(self) -> dt.date:
        return self.engine.now().date()

    def _info(self, argument: str) -> None:
        notes: list[str] = []
        date = self._date(argument, 'info', notes) if argument.strip() else self._today()
        lines = info_lines(date, self._today())
        print('\n'.join([style.value(lines[0]), *lines[1:], *_notes(notes)]))

    def _age(self, argument: str) -> None:
        born_text, on_text = (*re.split(r'\s+on\s+', argument.strip(), maxsplit=1, flags=re.IGNORECASE), '')[:2]
        if not born_text:
            raise CalcError('Give a date of birth, e.g. "age 3/4/1990" or "age 3/4/1990 on 12/25/2026"')
        today = self._today()
        notes: list[str] = []
        born = self._date(born_text, 'age', notes)
        on = self._date(on_text, 'age ... on', notes) if on_text else today
        lines = age_lines(born, on, today=today)
        rest = (style.dim(line) if line.startswith('(') else line for line in lines[1:])
        print('\n'.join([style.value(lines[0]), *rest, *_notes(notes)]))

    def _cal(self, argument: str) -> None:
        today = self._today()
        year, month, note = calendar_request(argument, today)
        lines = (
            year_lines(year, today, style.highlight)
            if month is None
            else month_lines(year, month, today, style.highlight)
        )
        print('\n'.join([style.heading(lines[0]), *lines[1:], *_notes([note] if note else [])]))

    def status(self) -> list[str]:
        if self.engine.sum_mode:
            return sum_status(self.engine.total_text())
        return [
            f'Enter a calculation like {style.cmd("9:30am + 5 hours 45 minutes")} or {style.cmd("5/16/26 - 1/20/26")}'
        ]

    def evaluate(self, text: str, request: Request | None = None) -> Output | None:
        result = self.engine.evaluate(text, request)
        return None if result is None else self._output(result)

    def snapshot(self) -> object:
        return self.engine.snapshot()

    def restore(self, state: object) -> None:
        self.engine.restore(state)

    def redisplay(self, request: Request) -> Output:
        return self._output(self.engine.redisplay(request))

    def _output(self, result: Result) -> Output:
        # the copied part is highlighted (after any "≈"): in the last line first, where sum mode's total is
        start = result.text.find(result.copy, result.text.rfind('\n') + 1)
        if start < 0:
            start = result.text.find(result.copy)
        if start < 0:
            start = len(result.text)
        end = start + len(result.copy)
        shown = result.text[:start] + style.value(result.text[start:end]) + result.text[end:]
        lines = [shown, *([result.stats] if result.stats else []), *_notes(list(result.notes))]
        if isinstance(result.value, Number):  # a plain number: "copy raw" gives it in full
            number = result.value.value
            plain = number if result.value.unit is None else None
            return Output('\n'.join(lines), result.copy, value=plain, raw=raw_text(number, self.settings.precision))
        return Output('\n'.join(lines), result.copy)

    def help_lines(self) -> list[str]:
        lines = self.help_intro()
        for _, section in self.help_sections().values():
            lines += ['', *section]
        return lines

    def help_intro(self) -> list[str]:
        return [
            style.heading('Time mode'),
            'Add and subtract times of day, durations and dates, with + - * / and brackets.',
            '',
            *style.table(
                [
                    [
                        'Times of day',
                        _codes('9:30am', '9:30 pm', '9pm', 'noon', 'midnight')
                        + style.dim('  (or 21:30 after a date)'),
                    ],
                    ['Durations', _codes('5 hours 45 minutes', '5h45m', '1:30', '1:02:03', '2 weeks', '3 months')],
                    [
                        '',
                        _codes('10 workdays')
                        + style.dim('  (ms, s, m/min, h/hr, d/day, w/wk, mo/month, y/yr, workday)'),
                    ],
                    ['Dates', _codes('5/16/26', '5/16/2026', '5/16', 'May 16, 2026', '2026-05-16', 'today')],
                    ['With a time', _codes('5/16/26 9:30am', 'today at noon', 'now')],
                ]
            ),
        ]

    def help_sections(self) -> dict[str, tuple[str, list[str]]]:
        c, d = style.cmd, style.dim
        examples = [
            style.heading('Examples'),
            *style.table([[c(line), d(f'-> {result}'), d(comment)] for line, result, comment in EXAMPLES]),
        ]
        reading = [
            style.heading('How input is read'),
            f'Dates are month/day/year. A number on its own, like {c("1:30")}, is hours and minutes; that only',
            'matters when it meets a time of day, a date or a unit, and then the result says how it was read.',
            "The same goes for every other guess (9:30 being am, 5/16 being this year): it's shown with the",
            f'result. Write {c("0:05:45")} for 5 minutes 45 seconds.',
            f'Convert with {c("in")} or {c("to")}:'
            f' {_codes("in minutes", "in hours", "in days", "in weeks", sep=", ")},'
            f' {c("in workdays")} (between dates),',
            f'{c("in 24h")}, {c("in iso")} (2026-05-16) and {c("in h:mm")} or {c("in h:mm:ss")}.'
            f' On its own, {c("in hours")} converts the last result,',
            f'and the last result stays what it was before the conversion, so {c("+= 1:00 in hours")} still works'
            ' on it.',
            f'{c("in 5 minutes")} and {c("in 3 days")} are times from now ({c("in 24 hours")} too, unless the last'
            ' result was a time of day).',
            f'Ranges: {c("9:30am to 5pm")} is the time between. They bind tighter than + and -,'
            f' so {c("9:30am to 5pm - 0:30")}',
            'takes off a lunch break. An end earlier than the start is the next day. Dates work too.',
            f'Amounts: {_codes("1 1/2 hours", "1/2 hour", "1/100 hour", "half an hour", "1 hour 30", sep=", ")}.'
            ' (1/2 on its own is still January 2.)',
            f'{c("until 5pm")}, {c("since 1/1")}, {c("days until 12/25")} and {c("workdays until 12/25")}'
            ' count from now, and work in sums.',
            f'{c("3 days ago")}, {c("2 weeks before 12/25")}, {c("ans")} (the last result) and {c("+= 1:15")}'
            ' work too.',
            f'Times of day wrap past midnight, so {c("10pm + 9:15")} is the next morning.'
            f' {c("clock 24")} shows times on a 24-hour clock.',
            f'Seconds are shown to a millionth (or to {c("places")}), marked "≈" when that rounds them.'
            f' With {c("commas on")}, {c("1,000 hours")} works.',
            "Dates use the computer's clock for today. Holidays and time zones aren't known; when the clocks change",
            'between two times (daylight saving time), a note says how much real time that is.',
        ]
        dates = [
            style.heading('Dates and sum mode'),
            f'{c("info 5/16/26")} gives the weekday, day of the year, ISO week, quarter and more;'
            f' {c("info")} alone is today.',
            f'{c("age 3/4/1990")} is how old someone born then is, and when their next birthday is'
            f' ({c("age 3/4/1990 on 12/25/2026")}).',
            f'{c("cal")} shows this month with today marked; {_codes("cal May", "cal 5/2027", "cal 2027", sep=", ")}'
            ' show others.',
            f'{c("sum")} adds up durations ({c("7:41")}) and ranges ({c("9:30am to 5pm")}) as you enter them;'
            f' {c("list")} shows them,',
            f'and {c("undo")} takes back the last one. Enter {c("sum")} again to finish.'
            f' {c("sum stats on")} also shows the count, mean, min and max.',
        ]
        commands = [
            style.heading('Time mode commands'),
            *style.table([[c(command.signature), command.summary] for command in self.commands()]),
        ]
        return {
            'examples': ('examples of what time mode works out', examples),
            'reading': ('how input is read, converting, ranges, "until" and "since"', reading),
            'dates': ('info, age, cal and sum mode', dates),
            'commands': ("time mode's commands", commands),
        }

    def suggestions(self, text: str, explicit: bool) -> list[Suggestion]:
        """Units after a number, units after "in", and the keywords and months otherwise."""
        m = re.search(r'([a-z]*)$', text, flags=re.IGNORECASE)
        word = m.group(1) if m else ''
        before = text[: len(text) - len(word)].rstrip()
        if not word and not explicit:
            return []
        if re.search(r'\b(?:in|to)$', before, flags=re.IGNORECASE):
            options = [('minutes', ''), ('hours', ''), ('seconds', ''), ('days', ''), ('weeks', ''), ('workdays', '')]
            options += [('months', 'a number of months'), ('years', 'a number of years')]
            options += [('iso', 'as an ISO date: 2026-05-16'), ('24h', 'on a 24-hour clock'), ('12h', 'as 3:15pm')]
            options += [('h:mm', 'a duration as hours and minutes'), ('h:mm:ss', 'with seconds')]
            m = re.search(r'([\w:]*)$', text)  # (h:mm has a colon in it)
            return matching(m.group(1) if m else word, options)
        if before[-1:].isdigit():
            units = ['minutes', 'hours', 'seconds', 'days', 'weeks', 'months', 'years', 'workdays', 'am', 'pm']
            return matching(word, ((unit, '') for unit in units if unit in DURATION_UNITS or unit in ('am', 'pm')))
        months = [name for name in MONTHS if len(name) > 3 or name == 'may']
        return matching(word, [*KEYWORDS.items(), *((name, 'month') for name in months)]) if word else []


def _notes(notes: list[str]) -> list[str]:
    return [style.dim(f'({note})') for note in notes]


def _codes(*examples: str, sep: str = '  ') -> str:
    return sep.join(style.cmd(example) for example in examples)
