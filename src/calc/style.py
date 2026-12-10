"""Colours and message formatting shared by every mode, so all output follows one set of rules.

    value(...)    yellow   results and setting values
    name(...)     green    names you can use: variables, imported names, setting names
    cmd(...)      cyan     something to type, in double quotes: "help"
    module(...)   blue     the module an imported name came from
    dim(...)               secondary information and examples' explanations
    heading(...)  bright   titles and section headings
    errors                 a red label ("Error", "NameError", ...) followed by the message

Messages are sentence case with no trailing full stop. Settings and other state are reported as
"<label> is currently <value>" when asked about, and "<label> is now <value>" after a change.
"""

import re
import traceback
from collections.abc import Iterable, Sequence
from fractions import Fraction

from colorama import Fore, Style

from .errors import EXPECTED_ERRORS, describe_error

RESET = Style.RESET_ALL

_ANSI_PAT = re.compile(r'\x1b\[[0-9;]*m')


def value(text: object) -> str:
    return f'{Fore.YELLOW}{text}{RESET}'


def name(text: object) -> str:
    return f'{Fore.GREEN}{text}{RESET}'


def cmd(text: object) -> str:
    return f'{Fore.CYAN}"{text}"{RESET}'


def module(text: object) -> str:
    return f'{Fore.BLUE}{text}{RESET}'


def dim(text: object) -> str:
    return f'{Style.DIM}{text}{RESET}'


def heading(text: object) -> str:
    return f'{Style.BRIGHT}{text}{RESET}'


def highlight(text: object) -> str:
    """Reversed colours, to pick out one item among others (today in a calendar)."""
    return f'\x1b[7m{text}{RESET}'


def prompt(text: str) -> str:
    return f'{Fore.MAGENTA}{text}{RESET}'


def problem(text: object) -> str:
    """A non-fatal problem worth noticing, such as a failed clipboard copy."""
    return f'{Fore.RED}{text}{RESET}'


def error_line(label: str, message: str) -> str:
    return f'{Fore.RED}{label}{RESET}: {message}'


def format_error(error: BaseException, *, debug: bool) -> str:
    """One line for expected errors; a full traceback in debug mode or for anything unexpected."""
    if debug or not isinstance(error, EXPECTED_ERRORS):
        return RESET + ''.join(traceback.format_exception(error)).rstrip()
    return error_line(*describe_error(error))


def strip_ansi(text: str) -> str:
    return _ANSI_PAT.sub('', text)


def plural(count: float | Fraction, word: str) -> str:
    """ "1 variable", "2 variables": `word` for a count of one (or minus one), else with an s."""
    return word if abs(count) == 1 else word + 's'


def choices(values: Iterable[object], conjunction: str = 'or', *, quote: bool = True) -> str:
    """'"a"', '"a" or "b"', '"a", "b", or "c"'."""
    q = '"' if quote else ''
    items = [f'{q}{item}{q}' for item in values]
    if len(items) <= 2:
        return f' {conjunction} '.join(items)
    return ', '.join(items[:-1]) + f', {conjunction} {items[-1]}'


def table(rows: Sequence[Sequence[str]], indent: int = 4, gap: int = 3, align: str = '') -> list[str]:
    """Lay out rows of cells as aligned columns. Cells may contain colour codes; short rows are fine.

    align: a letter per column, "l" (the default) or "r" for right-aligned, as for numbers."""
    widths: list[int] = []
    for row in rows:
        for i, cell in enumerate(row):
            width = len(strip_ansi(cell))
            if i == len(widths):
                widths.append(width)
            else:
                widths[i] = max(widths[i], width)
    lines = []
    for row in rows:
        cells = []
        for i, cell in enumerate(row):
            last = i == len(row) - 1
            room = ' ' * (widths[i] - len(strip_ansi(cell)))
            if align[i : i + 1] == 'r':
                cells.append(room + cell + ('' if last else ' ' * gap))
            else:
                cells.append(cell + ('' if last else room + ' ' * gap))
        lines.append((' ' * indent + ''.join(cells)).rstrip())
    return lines
