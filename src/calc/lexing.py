"""Syntax colouring for the prompt (#57): each mode splits a line into (style, text) fragments with
its own tokenizer, so the colours match what it will read. The styles are prompt_toolkit class
names, given colours in terminal.py; everything here is plain text in and out, so it can be tested
without a terminal.
"""

from typing import Final

type Fragments = list[tuple[str, str]]

NUMBER: Final = 'class:number'
NAME: Final = 'class:name'  # a variable you've defined (calc), a known word (time, fuses)
UNKNOWN: Final = 'class:unknown'  # a name or unit that isn't known
STRING: Final = 'class:string'
ERROR: Final = 'class:error'  # a closing bracket with no opening one
COMMAND: Final = 'class:command'
UNIT: Final = 'class:unit'
KEYWORD: Final = 'class:keyword'
TIME: Final = 'class:time'  # times of day and dates
COMMENT: Final = 'class:comment'

STYLES: Final[dict[str, str]] = {
    'number': '#d7af00',
    'name': '#5fd75f',
    'unknown': '#d78700',
    'string': '#87afd7',
    'error': 'bg:#870000 #ffffff',
    'command': '#00afaf bold',
    'unit': '#5fafff',
    'keyword': '#af87d7',
    'time': '#d7af00',
    'comment': '#808080 italic',
}


def plain(text: str) -> Fragments:
    return [('', text)] if text else []


def merge(fragments: Fragments) -> Fragments:
    """Join neighbouring fragments of the same style (and drop empty ones)."""
    merged: Fragments = []
    for style, text in fragments:
        if not text:
            continue
        if merged and merged[-1][0] == style:
            merged[-1] = (style, merged[-1][1] + text)
        else:
            merged.append((style, text))
    return merged
