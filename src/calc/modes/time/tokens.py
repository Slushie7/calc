"""Time mode's words and tokens: units, months, keywords, and splitting a line into tokens."""

import re
from dataclasses import dataclass
from fractions import Fraction
from functools import cache
from typing import Final

from ...errors import CalcError
from .values import DAY

# ----------------------------------------------------------------------------------------------
# Words
# ----------------------------------------------------------------------------------------------

# duration units: seconds each, and whether a duration made of them is shown in days
SECOND_UNITS: Final[dict[str, tuple[Fraction, bool]]] = {
    **dict.fromkeys(('ms', 'msec', 'msecs', 'millisecond', 'milliseconds'), (Fraction(1, 1000), False)),
    **dict.fromkeys(('s', 'sec', 'secs', 'second', 'seconds'), (Fraction(1), False)),
    **dict.fromkeys(('m', 'min', 'mins', 'minute', 'minutes'), (Fraction(60), False)),
    **dict.fromkeys(('h', 'hr', 'hrs', 'hour', 'hours'), (Fraction(3600), False)),
    **dict.fromkeys(('d', 'day', 'days'), (Fraction(DAY), True)),
    **dict.fromkeys(('w', 'wk', 'wks', 'week', 'weeks'), (Fraction(7 * DAY), True)),
}
MONTH_UNITS: Final[dict[str, int]] = {
    **dict.fromkeys(('mo', 'mos', 'month', 'months'), 1),
    **dict.fromkeys(('y', 'yr', 'yrs', 'year', 'years'), 12),
}
WORKDAY_UNITS: Final = frozenset(('workday', 'workdays', 'weekday', 'weekdays'))
DURATION_UNITS: Final = frozenset(SECOND_UNITS) | frozenset(MONTH_UNITS) | WORKDAY_UNITS

# what "in <unit>" can convert a duration to: (singular name, seconds)
CONVERSIONS: Final[dict[str, tuple[str, Fraction]]] = {
    **dict.fromkeys(('ms', 'msec', 'millisecond', 'milliseconds'), ('millisecond', Fraction(1, 1000))),
    **dict.fromkeys(('s', 'sec', 'secs', 'second', 'seconds'), ('second', Fraction(1))),
    **dict.fromkeys(('m', 'min', 'mins', 'minute', 'minutes'), ('minute', Fraction(60))),
    **dict.fromkeys(('h', 'hr', 'hrs', 'hour', 'hours'), ('hour', Fraction(3600))),
    **dict.fromkeys(('d', 'day', 'days'), ('day', Fraction(DAY))),
    **dict.fromkeys(('w', 'wk', 'wks', 'week', 'weeks'), ('week', Fraction(7 * DAY))),
}

MONTH_NAMES: Final = (
    'January', 'February', 'March', 'April', 'May', 'June',
    'July', 'August', 'September', 'October', 'November', 'December',
)  # fmt: skip
MONTHS: Final[dict[str, int]] = {'sept': 9}
for _number, _name in enumerate(MONTH_NAMES, start=1):
    MONTHS[_name.lower()] = MONTHS[_name[:3].lower()] = _number

# the words time mode knows besides units and months, for Tab completion
KEYWORDS: Final[dict[str, str]] = {
    'now': 'the current date and time',
    'today': "today's date",
    'tomorrow': "tomorrow's date",
    'yesterday': "yesterday's date",
    'noon': '12:00pm',
    'midnight': '12:00am',
    'ans': 'the last result',
    'ago': 'before now: "3 days ago"',
    'from': 'after a date: "90 days from 5/16/26"',
    'after': 'the same as "from"',
    'before': 'before a date: "2 weeks before 12/25"',
    'in': 'convert: "in minutes", "in 24h", "in iso", "in h:mm"',
    'to': 'a range: "9:30am to 5pm"; or convert: "to minutes"',
    'until': 'the time from now until a date or time: "until 5pm", "days until 12/25"',
    'since': 'the time since a date or time: "since 1/1", "weeks since 1/1"',
    'half': 'half a unit: "half an hour"',
    'iso': 'as an ISO date: "in iso" (2026-05-16)',
}
# words after "in" or "to" that make it a conversion rather than a range ("to minutes", "to 5pm")
FORMAT_WORDS: Final = frozenset({'iso'})
# words that end an amount: "1 hour 30" is followed by one of these, or an operator, or the end
_AFTER_AMOUNT: Final = frozenset({'in', 'to', 'as', 'ago', 'from', 'after', 'before', 'and'})

# ----------------------------------------------------------------------------------------------
# Tokens
# ----------------------------------------------------------------------------------------------

_HALF: Final = r'(?:[ap]\.?m\.?|[ap])(?![a-z])'  # am, pm, a.m., p.m., a, p
# a number with commas grouping its digits ("1,000"), with "commas on": three digits after each comma
_GROUPED: Final = r'\d{1,3}(?:,\d{3})+(?![\d,])(?:\.\d*)?|'


@cache
def token_pattern(commas: bool = False) -> re.Pattern[str]:
    """The pattern that splits a line into tokens; with `commas`, a number can have grouping commas."""
    return re.compile(
        rf"""
        (?P<space>\s+)
        | (?P<iso>\d{{4}}-\d{{1,2}}-\d{{1,2}})(?!\d)
        | (?P<date>\d{{1,2}}/\d{{1,2}}(?:/\d+)?)(?![\d/])
        | (?P<ratio>\d+/\d+)(?![\d/])
        | (?P<format>h:mm(?::ss)?)(?![\w:])
        | (?P<clock>\d+:\d{{2}}(?::\d{{2}}(?:\.\d+)?)?)(?:\s*(?P<clock_half>{_HALF}))?
        | (?P<hour>\d{{1,2}})\s*(?P<hour_half>[ap]\.?m\.?)(?![a-z])
        | (?P<number>{_GROUPED if commas else ''}\d+(?:\.\d*)?|\.\d+)
        | (?P<word>[a-z]+\.?)
        | (?P<op>[-+*/(),])
        """,
        flags=re.IGNORECASE | re.VERBOSE,
    )


_TOKEN_PAT: Final = token_pattern()


@dataclass(frozen=True)
class Token:
    # format (h:mm), iso, date, ratio (1/100: a fraction that can't be a date), clock, hour, number, word, op, end
    kind: str
    text: str
    half: str | None = None  # "am"/"pm" for clock and hour tokens that have one

    @property
    def word(self) -> str:
        return self.text.lower().rstrip('.') if self.kind == 'word' else ''

    @property
    def fraction(self) -> bool:
        """A "1/2" that might be a fraction rather than a date (it is one when a unit follows), or a "1/100"."""
        return self.kind == 'ratio' or (self.kind == 'date' and self.text.count('/') == 1)

    @property
    def ends_amount(self) -> bool:
        """Whether this can follow a bare number that ends a duration, as in "1 hour 30"."""
        return self.kind == 'end' or (self.kind == 'op' and self.text in '+-*/)') or self.word in _AFTER_AMOUNT


def tokenize(text: str, *, commas: bool = False) -> list[Token]:
    """`text` as tokens, ending with an "end" token. commas: numbers may have grouping commas ("1,000 hours")."""
    pattern = token_pattern(commas)
    tokens: list[Token] = []
    position = 0
    while position < len(text):
        m = pattern.match(text, position)
        if m is None:
            raise CalcError(f'Unexpected "{text[position]}" in "{text.strip()}"')
        position = m.end()
        if m.group('space') is not None:
            continue
        if m.group('clock') is not None:
            tokens.append(Token('clock', m.group('clock'), _half(m.group('clock_half'))))
        elif m.group('hour') is not None:
            tokens.append(Token('hour', m.group('hour'), _half(m.group('hour_half'))))
        else:
            kinds = ('format', 'iso', 'date', 'ratio', 'number', 'word', 'op')
            name = next(name for name in kinds if m.group(name) is not None)
            tokens.append(Token(name, m.group(name)))
    tokens.append(Token('end', ''))
    return tokens


def _half(text: str | None) -> str | None:
    return None if text is None else ('am' if text[0].lower() == 'a' else 'pm')
