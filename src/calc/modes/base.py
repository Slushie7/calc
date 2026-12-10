"""The interface every mode implements."""

import copy
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import ClassVar

from ..commands import Command
from ..completion import Suggestion
from ..display import Request, split_request
from ..errors import CalcError
from ..lexing import Fragments, plain
from ..settings import SUM_STATS, Setting, Settings, run_setting_command
from ..style import cmd, dim, name, strip_ansi, table, value


@dataclass(frozen=True)
class Output:
    """What a mode produced for one line of input."""

    text: str  # printed as-is
    copy: str | None = None  # what goes on the clipboard; None when there's nothing worth copying
    value: object = None  # the plain number behind the result, when it is one (carried to another mode)
    raw: str | None = None  # the full-precision value for "copy raw"; None means the same as `copy`
    # why a result can't be copied ("it's a function"): "copy" then says so, rather than copying the
    # result before it. None: the line wasn't a result (an import, a list), so "copy" still copies that one.
    uncopyable: str | None = None


class Mode(ABC):
    """A calculator mode.

    Subclasses set the class attributes and implement `help_lines` and `evaluate`. Everything that
    isn't specific to a mode (help, settings, copying, switching modes, errors) is handled by the
    app, so it works the same way in every mode.

    One instance of each mode lives for the whole session, so a mode keeps its state (variables,
    the selected fuse type, ...) while you're using another one.
    """

    name: ClassVar[str]  # what you type to switch to it
    title: ClassVar[str]  # shown when the mode starts
    summary: ClassVar[str]  # one line for the list of modes
    aliases: ClassVar[tuple[str, ...]] = ()  # other words that switch to it ("conv")
    settings_group: ClassVar[str | None] = None  # settings listed in the intro, besides the general ones
    extra_settings: ClassVar[tuple[str, ...]] = ()  # other settings that change its results, for the intro

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.last_copy: str | None = None  # the last result's clipboard text, for "copy" and Ctrl+C
        self.last_output: Output | None = None  # the last result, for "copy raw" and "copy formatted"
        # every word that runs a command in this mode (set by the app)
        self.command_words: frozenset[str] = frozenset()
        # set by a command that asks "are you sure?": run if the next line is "y" or "yes"
        self.pending_confirmation: Callable[[], None] | None = None
        # saves a setting a mode's command changed, as the setting's own command would (set by the app)
        self.save_setting: Callable[[Setting], None] = lambda _setting: None

    @property
    def prompt(self) -> str:
        """The prompt, without colour."""
        return '>>> '

    def commands(self) -> Sequence[Command]:
        """Commands that only exist in this mode."""
        return ()

    def status(self) -> list[str]:
        """Extra lines shown under the title when the mode starts."""
        return []

    def suggestions(self, text: str, explicit: bool) -> list[Suggestion]:
        """Completions for `text` (everything before the cursor) that isn't a command.

        explicit: True when the user pressed Tab. When it's False the user is just typing, and the
        suggestions pop up by themselves, so only offer them where the choices are a short, fixed
        list (option values, units), never for ordinary expressions.
        """
        return []

    def error_hint(self, text: str, error: Exception) -> str | None:
        """A line to show under the error that `text` caused, pointing somewhere more useful; or None."""
        return None

    @abstractmethod
    def help_lines(self) -> list[str]:
        """This mode's part of the help text (general commands and settings are added by the app)."""

    def help_sections(self) -> dict[str, tuple[str, list[str]]]:
        """Parts of the help that "help <topic>" shows on their own: topic -> (one line about it, its lines).
        A mode with none has all of its help shown by "help"."""
        return {}

    def help_intro(self) -> list[str]:
        """What "help" shows about the mode above its topics: the help up to the first blank line."""
        lines = self.help_lines()
        return lines[: lines.index('')] if '' in lines else lines

    def known_names(self) -> list[str]:
        """Names of the user's own and the mode's (variables, functions), for "did you mean" after a typo."""
        return []

    def sum_stats_command(self, argument: str) -> bool:
        """For a mode with sum mode: "sum stats", "sum stats on|off|reset" show or change the sumstats setting.
        False when there's no argument (a plain "sum", which turns sum mode on or off)."""
        if not argument.strip():
            return False
        word, _, rest = argument.strip().partition(' ')
        if word.lower() != 'stats':
            raise CalcError(f'Expected "sum", or "sum stats" with "on" or "off", not "sum {argument.strip()}"')
        if run_setting_command(SUM_STATS, self.settings, rest):
            self.save_setting(SUM_STATS)
        return True

    def split_request(self, text: str) -> tuple[str, Request | None]:
        """`text` without a trailing display request ("... as fraction 16", "in hex"), and the request."""
        return split_request(text)

    # --- the session --------------------------------------------------------------------------

    def session_started(self) -> list[str]:
        """Called once when the calculator starts; returns lines to show (e.g. variables loaded automatically)."""
        return []

    def state_changed(self) -> None:  # noqa: B027 - most modes have nothing to do
        """Called after a line changed this mode's state (anything undo could take back)."""

    @abstractmethod
    def evaluate(self, text: str, request: Request | None = None) -> Output | None:
        """Handle a line that isn't a command. Return None when there is nothing to show.

        request: how to show the result, from a trailing "as fraction", "in hex 8" and so on.
        Problems are reported by raising: CalcError for anything the mode can explain itself.
        """

    def redisplay(self, request: Request) -> Output | None:
        """The last result again, shown as `request` says ("as hex" on its own)."""
        raise CalcError(f'There is no result to show {request}')

    # --- undo ---------------------------------------------------------------------------------

    def snapshot(self) -> object:
        """Everything "undo" restores: the mode's results and variables (not its settings)."""
        return None

    def restore(self, state: object) -> None:
        """Go back to a state that snapshot() returned."""
        del state  # nothing to restore by default

    def same_state(self, a: object, b: object) -> bool:
        """Whether two snapshots are the same, so a line that changed nothing isn't an undo step.

        Identity, not equality, item by item for a tuple: a line that gave the same result again still
        made a new one, and is a step of its own (as in calc mode, where "x = 5" twice is two steps).
        """
        if isinstance(a, tuple) and isinstance(b, tuple):
            return len(a) == len(b) and all(x is y for x, y in zip(a, b, strict=True))
        return a is b

    # --- the interactive prompt ---------------------------------------------------------------

    def defines(self, word: str) -> bool:
        """Whether `word` is a name of the user's own here (a variable), rather than a mistyped command."""
        del word
        return False

    def status_items(self) -> list[str]:
        """What the status bar shows for this mode, besides the mode name and undo steps (#58)."""
        return []

    def preview(self, text: str, request: Request | None = None) -> str | None:
        """What `text` would give, for the live preview (#56), without changing anything; None for nothing.

        It runs on a background thread. This default works on a shallow copy of the mode, which is
        enough for a mode whose evaluate() only ever rebinds its attributes (never changes an object
        in place). The first line of the result is shown.
        """
        clone = copy.copy(self)
        output = (
            clone.redisplay(request) if request is not None and not text.strip() else clone.evaluate(text, request)
        )
        if output is None or not output.text:
            return None
        return strip_ansi(output.text).splitlines()[0]

    def highlight(self, text: str) -> Fragments:
        """`text` split into (style, text) fragments for colouring (#57); see lexing.py."""
        return plain(text)


# --- sum mode's messages, the same in every mode that has one -------------------------------


def total_line(total: str, label: str = 'Total', *, styled: bool = True) -> str:
    return f'{name(label)}: {value(total)}' if styled else f'{label}: {total}'


def sum_toggled(enabled: bool, what: str, total: str) -> str:
    """What "sum" prints: `what` is what gets added ("number", "duration")."""
    if enabled:
        return f'Sum mode is now {value("enabled")}: each {what} you enter is added to the total\n{total_line(total)}'
    return f'Sum mode is now {value("disabled")}\n{total_line(total, "Final total")}'


def sum_added(amount: str, *, negative: bool, total: str, styled: bool = True) -> str:
    """What an entry in sum mode prints: `amount` without its sign. `styled`: colour the total (time
    mode colours the copied part itself)."""
    verb, preposition = ('Subtracted', 'from') if negative else ('Added', 'to')
    return f'{verb} {amount} {preposition} the total\n{total_line(total, styled=styled)}'


def sum_stats_line(count: int, mean: str, low: str, high: str) -> str:
    """The stats sum mode shows with "sum stats on", already formatted: "Count: 3  Mean: 2  Min: -4  Max: 5"."""
    parts = [('Count', str(count)), ('Mean', mean), ('Min', low), ('Max', high)]
    return '  '.join(f'{dim(label)}: {text}' for label, text in parts)


SUM_COMMAND_USAGE = '[stats [on|off]]'


def is_sum_stats(argument: str) -> bool:
    """Whether "sum <argument>" is the sum command's "stats": "sum stats off" is, "sum + 5" isn't."""
    words = argument.split(maxsplit=1)
    return bool(words) and words[0].lower() == 'stats'


def sum_status(total: str) -> list[str]:
    """The intro's lines while sum mode is on."""
    return [f'Sum mode is currently {value("enabled")}', total_line(total)]


def sum_list(entries: Sequence[tuple[str, str]], *, sum_mode: bool) -> str:
    """What sum mode's "list" shows: each entry (amount, total after it), already formatted."""
    if not entries:
        hint = '' if sum_mode else f': enter {cmd("sum")} to start a running total'
        return f'There are no entries in the sum yet{hint}'
    rows = [
        [dim(f'{number}.'), amount, dim('total'), value(total)] for number, (amount, total) in enumerate(entries, 1)
    ]
    return '\n'.join(table(rows, align='rrlr'))
