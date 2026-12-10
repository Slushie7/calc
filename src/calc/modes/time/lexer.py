"""Colouring time-mode input (#57), with time mode's own token pattern."""

from typing import Final

from ... import lexing
from ...lexing import Fragments
from .tokens import _TOKEN_PAT, DURATION_UNITS, KEYWORDS, MONTHS

# words that are part of the grammar besides the keywords: "9 a.m.", "today at noon", "2 weeks and 3 days"
_GRAMMAR: Final = frozenset({'am', 'pm', 'a', 'an', 'p', 'at', 'on', 'and', 'business', 'work', 'h', 'hr', 'hours'})


def highlight_time(text: str) -> Fragments:
    """Times and dates, numbers, duration units, keywords, and words time mode doesn't know."""
    fragments: Fragments = []
    position = 0
    while position < len(text):
        m = _TOKEN_PAT.match(text, position)
        if m is None:
            fragments.append((lexing.ERROR, text[position:]))
            break
        position = m.end()
        fragments.append((_style(m.lastgroup or '', m.group().lower().rstrip('.')), m.group()))
    return lexing.merge(fragments)


_KIND_STYLES: Final = {
    'clock': lexing.TIME,
    'clock_half': lexing.TIME,  # (the last group matched in "9:30am")
    'hour': lexing.TIME,
    'hour_half': lexing.TIME,
    'date': lexing.TIME,
    'iso': lexing.TIME,
    'ratio': lexing.NUMBER,
    'number': lexing.NUMBER,
    'format': lexing.KEYWORD,
}


def _style(kind: str, word: str) -> str:
    if kind != 'word':
        return _KIND_STYLES.get(kind, '')
    if word in DURATION_UNITS:
        return lexing.UNIT
    if word in KEYWORDS or word in MONTHS or word in _GRAMMAR:
        return lexing.KEYWORD
    return lexing.UNKNOWN
