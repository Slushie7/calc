"""Completion suggestions, independent of the terminal library that shows them.

The app and each mode turn the text before the cursor into a list of Suggestions; terminal.py
shows them in prompt_toolkit's pop-up menu. Keeping the logic here makes it testable without a
terminal.
"""

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class Suggestion:
    text: str  # what replaces the word being completed
    replace: int  # how many characters before the cursor it replaces
    meta: str = ''  # a short description shown beside it


def matching(word: str, options: Iterable[tuple[str, str]]) -> list[Suggestion]:
    """Options (text, description) that start with `word`, case-insensitively, each replacing `word`."""
    lowered = word.lower()
    seen: set[str] = set()
    found = []
    for text, meta in options:
        if text.lower().startswith(lowered) and text not in seen:
            seen.add(text)
            found.append(Suggestion(text, len(word), meta))
    return found


def current_word(text: str, extra: str = '_.') -> str:
    """The run of letters, digits and `extra` characters at the end of `text` (possibly empty)."""
    start = len(text)
    while start > 0 and (text[start - 1].isalnum() or text[start - 1] in extra):
        start -= 1
    return text[start:]
