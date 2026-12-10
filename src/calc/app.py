"""The REPL: reads lines, runs commands, and hands everything else to the current mode.

Everything that isn't specific to one mode lives here, so it works the same in every mode:
help, settings (and saving them), switching modes, copying results, completion, clearing the
screen and reporting errors.
"""

import difflib
import math
import re
import sys
import threading
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, fields
from decimal import Decimal
from fractions import Fraction
from functools import partial
from pathlib import Path
from typing import Final, Protocol

from colorama import just_fix_windows_console

from . import lexing, style
from .clipboard import ClipboardError, copy_text
from .commands import Command, CommandTable, ParsedLine
from .completion import Suggestion, matching
from .display import raw_text
from .errors import CalcError
from .lexing import Fragments
from .modes import MODES, Mode
from .modes.base import Output
from .persistence import SettingsStore, data_directory
from .settings import GENERAL, SETTINGS, Setting, Settings, find_setting

# What Ctrl+W or Ctrl+Z then Enter types in a plain console, without prompt_toolkit: ways out kept from
# before. (With prompt_toolkit, Ctrl+Z undoes typing and Ctrl+W deletes a word, as in other programs.)
_CTRL_W = '\x17'
_CTRL_Z = '\x1a'
PREVIEW_WIDTH: Final = 200  # the longest live preview shown; more is cut off with "…"

# Characters that arrive with pasted text but can't be seen: a byte-order mark (which some
# programs put at the start of copied text), zero-width spaces and word joiners. Python refuses
# them outside strings ("invalid non-printable character U+FEFF"), and they mean nothing in a
# number, so they're removed. No-break spaces, from web pages and documents, become spaces.
_INVISIBLE: Final = dict.fromkeys(map(ord, '\ufeff\u200b\u2060\u180e'))
_SPACES: Final = {ord('\u00a0'): ' ', ord('\u202f'): ' ', ord('\u2007'): ' '}

# After a variable's name, any of these starts an expression rather than a command's argument: with a
# variable called width, "width + 1" adds to it, while "width 32" is still the setting
_OPERATOR_STARTS: Final = tuple('+-*/%<>=!&|^@([.,')

# Pasted lines: a line ending with one of these continues on the next ("1 +" then "2"); so does a line
# followed by one starting with an operator that can't start an expression ("12.5" then "* 2"), or by one
# that closes a bracket. "+" and "-" can start a line of their own, as signs: a pasted column "10", "-5".
_CONTINUED_BY: Final = tuple('+-*/%@&|^<>=([{,\\')
_CONTINUES: Final = (*'*/%@&|^)]}.', '==', '!=', '<', '>')
_HELP_ALL: Final = ('all', 'everything')


@dataclass(frozen=True)
class UndoStep:
    """One line that can be taken back: the mode's state before it, and what "copy" would have copied."""

    line: str
    state: object
    copy: str | None
    output: Output | None


def clean_input(raw: str) -> str:
    """A line as typed or pasted: without invisible characters (see _INVISIBLE), with line breaks as "\\n", and
    without any at the start or end (copying a cell in Excel puts one after it)."""
    text = raw.translate(_INVISIBLE).translate(_SPACES)
    return text.replace('\r\n', '\n').replace('\r', '\n').strip('\n')


def pasted_lines(text: str) -> list[str]:
    """The lines of pasted text, each to be run in turn, with a line that's plainly unfinished joined to the next:
    one ending with an operator, a comma or an open bracket, or followed by one starting with "*", "/", ")" and
    the like. Blank lines are left out."""
    lines: list[str] = []
    for raw_line in text.split('\n'):
        line = raw_line.strip()
        if not line:
            continue
        if lines and (lines[-1].endswith(_CONTINUED_BY) or line.startswith(_CONTINUES) or _open_brackets(lines[-1])):
            previous = lines.pop()
            lines.append(previous.removesuffix('\\').rstrip() + ' ' + line)
        else:
            lines.append(line)
    return lines


def _open_brackets(text: str) -> bool:
    """Whether `text` leaves a bracket open (ignoring brackets inside quotes)."""
    depth = 0
    quote = ''
    for char in text:
        if quote:
            if char == quote:
                quote = ''
        elif char in '\'"':
            quote = char
        elif char in '([{':
            depth += 1
        elif char in ')]}':
            depth -= 1
    return depth > 0


class LineReader(Protocol):
    def read(self, prompt: str, default: str = '') -> str:
        """One line of input. `default` is text to start the line with, ready to edit, where that's possible."""
        ...


class PlainReader:
    """input(), for when prompt_toolkit isn't available or input isn't coming from a console."""

    def read(self, prompt: str, default: str = '') -> str:
        del default  # input() can't start a line with text in it
        return input(prompt)


class App:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        copier: Callable[[str], None] = copy_text,
        store: SettingsStore | None = None,
    ) -> None:
        """copier: puts text on the clipboard. store: where settings are saved (None: they aren't).
        Tests pass a fake copier and no store."""
        self.settings = settings if settings is not None else Settings()
        self._copier = copier
        self.store = store
        self.modes: dict[str, Mode] = {mode_type.name: mode_type(self.settings) for mode_type in MODES}
        self.mode: Mode = next(iter(self.modes.values()))
        self.running = True
        self.undo_steps: dict[str, list[UndoStep]] = {name: [] for name in self.modes}  # each mode's own
        self.prefill = ''  # text the next prompt starts with (a number carried to another mode)
        self.reader_warning: str | None = None  # why the plain prompt is in use, when it shouldn't be
        self._undoing = False  # set by "undo", so that taking a step back isn't itself a step
        self._quiet = False  # set by commands whose output shouldn't be followed by a blank line
        self._evaluated = ''  # the line being handled (after "convert", in "convert 5 km to mi")
        self._delegated = False  # set when a line ran another as its own step ("convert 5 km to mi" ran "5 km to mi")
        self._introduced: set[str] = set()  # modes whose full introduction has been shown
        # Held while a line is handled; the live preview, on its own thread, skips a line rather than wait,
        # so it never works with a mode or settings that are half-way through changing.
        self._lock = threading.RLock()
        # the words that switch modes ("conv" too), and the mode each switches to
        self._mode_words = {word: mode.name for mode in self.modes.values() for word in (mode.name, *mode.aliases)}

        self.commands = CommandTable(self._general_commands())
        self.setting_commands = CommandTable(
            Command(
                setting.names,
                setting.summary,
                partial(self._setting_command, setting),
                setting.usage,
                partial(self._setting_options, setting),
            )
            for setting in SETTINGS
        )
        self.mode_commands = {name: CommandTable(mode.commands()) for name, mode in self.modes.items()}
        self._check_command_names()
        for name, mode in self.modes.items():
            tables = (self.commands, self.setting_commands, self.mode_commands[name])
            mode.command_words = frozenset().union(*(table.names() for table in tables))

    def _general_commands(self) -> list[Command]:
        commands = [
            Command(
                ('help', '?'),
                'an overview of help; "help all" shows all of it, "help <topic>" one part, command, setting or mode',
                self._help,
                '[topic|all]',
                self._help_topics,
            ),
            Command(
                ('settings', 'config'),
                'list every setting; "settings reset" puts them all back to their defaults (after asking)',
                self._settings_command,
                '[reset]',
                lambda: [('reset', 'put every setting back to its default')],
            ),
            Command(
                ('mode', 'modes'),
                'list the modes, or switch to one (and run a line there: "mode convert 5 km to mi")',
                self._mode_command,
                '[name [line]]',
                lambda: ((name, mode.summary) for name, mode in self.modes.items()),
            ),
        ]
        commands += [
            Command(
                (mode.name, *mode.aliases),
                f'switch to {mode.name} mode; with a line after it, switch and run that line there',
                partial(self._switch_command, mode.name),
                '[line]',
            )
            for mode in self.modes.values()
        ]
        commands += [
            Command(
                ('copy',),
                'copy the last result as shown (so does Ctrl+C at the prompt); "copy raw" copies it at full'
                ' precision, "copy formatted" the whole line as shown',
                self._copy_command,
                '[raw|formatted]',
                lambda: [
                    ('raw', 'the full-precision value: no rounding, commas or ≈'),
                    ('formatted', 'the whole result line, as shown'),
                ],
            ),
            Command(
                ('undo',), 'take back the last line that changed something (a result, a variable, ...)', self._undo
            ),
            Command(('cls', 'clear'), 'clear the screen', self._clear_screen),
            Command(
                ('exit', 'quit', 'break', _CTRL_W, _CTRL_Z),
                'leave the calculator (so does Ctrl+D on an empty line)',
                self._exit,
            ),
        ]
        return commands

    def _undo(self, _argument: str) -> None:
        steps = self.undo_steps[self.mode.name]
        if not self.settings.undo:
            print(f'Undo is turned off: enter {style.cmd("undolimit 50")} to turn it on')
            return
        if not steps:
            print('There is nothing to undo')
            return
        step = steps.pop()
        self.mode.restore(step.state)
        self.mode.last_copy, self.mode.last_output = step.copy, step.output
        self._undoing = True
        left = (
            f'{len(steps)} more {"step" if len(steps) == 1 else "steps"} can be undone'
            if steps
            else 'nothing more to undo'
        )
        print(f'Undid {style.cmd(step.line)} {style.dim(f"({left})")}')

    def _check_command_names(self) -> None:
        """Catch two commands claiming the same word when the app starts, rather than one silently winning."""
        shared = self.commands.names() & self.setting_commands.names()
        for table in self.mode_commands.values():
            shared |= table.names() & (self.commands.names() | self.setting_commands.names())
        if shared:
            raise ValueError(f'Command names used more than once: {sorted(shared)}')

    def _tables(self, mode: Mode | None = None) -> list[CommandTable]:
        """The command tables in force in `mode` (default: the current one), in the order they're searched."""
        return [self.commands, self.setting_commands, self.mode_commands[(mode or self.mode).name]]

    def _command_for(self, line: ParsedLine, mode: Mode | None = None) -> Command | None:
        """The command `line` runs in `mode` (default: the current one), or None if it's for the mode to evaluate."""
        mode = mode or self.mode
        if not line.text:
            return None
        if line.argument.startswith(_OPERATOR_STARTS) and mode.defines(line.head):
            return None  # "width + 1", with a variable called width
        for table in self._tables(mode):
            command = table.match(line)
            if command is not None:
                return command
        return None

    def _switch_target(self, line: ParsedLine, command: Command | None) -> str | None:
        """The mode a line such as "convert 5 km to mi" switches to before running the rest, or None."""
        if command is None or not line.argument or command is not self.commands.get(line.head):
            return None  # (a mode can't have a command of its own with a mode's name: see _check_command_names)
        if line.head in self._mode_words:
            return self._mode_words[line.head]
        words = line.argument.split(maxsplit=1)
        if command.name == 'mode' and len(words) == 2:
            return self._mode_name(words[0])
        return None

    def _statement(self, line: ParsedLine) -> str:
        """The line to run after switching modes: "5 km to mi" in "convert 5 km to mi" or "mode convert 5 km to mi"."""
        if line.head in self._mode_words:
            return line.argument
        return line.argument.split(maxsplit=1)[1]

    # ----------------------------------------------------------------------------------------
    # The loop
    # ----------------------------------------------------------------------------------------

    def run(self, reader: LineReader | None = None, startup_warnings: Sequence[str] = ()) -> None:
        just_fix_windows_console()  # enables colours in cmd.exe and PowerShell
        if reader is None:
            reader = self.make_reader()
        self.print_intro()
        if self.reader_warning is not None:
            print(style.dim(self.reader_warning))
        for warning in startup_warnings:
            print(style.problem(warning))
        for mode in self.modes.values():
            for line in mode.session_started():
                print(line)
        print()
        while self.running:
            default, self.prefill = self.prefill, ''
            try:
                raw = reader.read(style.prompt(self.mode.prompt), default)
            except EOFError:  # Ctrl+D on an empty line (or Ctrl+Z then Enter, in a plain console)
                break
            except KeyboardInterrupt:  # Ctrl+C in a plain console copies the last result
                self.copy_last()
                self.prefill = default  # and the number carried from another mode is still there
                continue
            except Exception as error:  # the console couldn't be driven after all
                if isinstance(reader, PlainReader):
                    raise
                print(style.problem(f'(the enhanced prompt failed, so using a plain one: {error})'))
                reader = PlainReader()
                continue
            self.process(raw)

    def make_reader(self) -> LineReader:
        """prompt_toolkit's reader when this is an interactive console, else plain input(). When prompt_toolkit
        should have been used but couldn't be, reader_warning says why."""
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            return PlainReader()
        try:
            from .terminal import Hooks, PromptReader  # noqa: PLC0415 - optional: prompt_toolkit may be missing
        except ImportError:
            self.reader_warning = (
                "(prompt_toolkit isn't installed, so there's no history, Tab completion, colouring, preview or"
                ' status bar: "pip install prompt_toolkit" adds them)'
            )
            return PlainReader()
        try:
            hooks = Hooks(status=self.status_line, preview=self.preview, highlight=self.highlight, copy=self.copy_last)
            return PromptReader(self.suggestions, data_directory() / 'history.txt', hooks)
        except Exception as error:  # noqa: BLE001 - this console isn't one prompt_toolkit can drive
            self.reader_warning = (
                f"(the enhanced prompt couldn't start in this console ({type(error).__name__}: {error}), so a"
                ' plain one is used: no history, Tab completion or preview)'
            )
            return PlainReader()

    def process(self, raw: str) -> None:
        """Handle one line of input, reporting any error, then print a blank line to separate it from the next.

        Pasted text with several lines runs each line in turn, as if each had been typed (see pasted_lines)."""
        raw = clean_input(raw)
        lines = pasted_lines(raw) if '\n' in raw else [raw]
        if len(lines) <= 1:
            self._process_line(lines[0] if lines else raw)
            return
        for line in lines:
            if not self.running:
                break
            print(style.dim(f'{self.mode.prompt}{line}'))  # each line, as if it had been typed
            self._process_line(line)

    def _process_line(self, raw: str) -> None:
        if not raw.strip() and self.mode.pending_confirmation is None:
            return  # (an empty line does answer "are you sure?": it cancels)
        self._quiet = False
        self._evaluated = raw.strip()
        printed = True
        try:
            printed = self.handle(raw)
        except KeyboardInterrupt:  # Ctrl+C during a long calculation
            print(f'\n{style.dim("(cancelled)")}')
        except Exception as error:  # noqa: BLE001 - every error is reported, and the loop goes on
            print(style.format_error(error, debug=self.settings.debug))
            evaluated = self._evaluated  # the part after "convert" in "convert 5 km to mi"
            if (elsewhere := self._other_mode_hint(evaluated)) is not None:
                print(style.dim(elsewhere))
            elif isinstance(error, (NameError, SyntaxError)):
                self._command_hint(evaluated, error)
            if (hint := self.mode.error_hint(evaluated, error)) is not None:
                print(style.dim(hint))
        if self.running and printed and not self._quiet:
            print()

    def _modes_with_command(self, word: str) -> list[str]:
        """The other modes where `word` is a command, when it isn't one in this mode."""
        if any(table.get(word) is not None for table in self._tables()):
            return []
        return [name for name, table in self.mode_commands.items() if name != self.mode.name and table.get(word)]

    def _other_mode_hint(self, raw: str) -> str | None:
        """After an error from a line that starts with another mode's command ("cal" in calc mode)."""
        word = ParsedLine.parse(raw).head
        modes = self._modes_with_command(word)
        if not modes or self.mode.defines(word):  # "cal = 4", then "cal + 'a'": the variable was meant
            return None
        where = style.choices([f'{name} mode' for name in modes], 'and', quote=False)
        switch = f', so enter {style.choices(modes, "or")} first' if len(modes) <= 2 else ''
        return f'("{word}" is a command in {where}{switch})'

    def _command_hint(self, raw: str, error: Exception) -> None:
        """After a NameError or SyntaxError from a line that looks like a mistyped command:

        - "HELP", "COMMAS On": commands are matched case-sensitively, like Python's names, so
          "Decimal" on its own is the class, not the setting
        - "undo 5", "reset all": a command that takes nothing after it was given something, so the
          line was evaluated as an expression instead
        - "hepl": one word that's nothing at all, but close to a command or a name: did you mean "help"?
        """
        line = ParsedLine.parse(raw)
        word = line.head
        if word != word.lower() and any(table.get(word.lower()) for table in self._tables()):
            print(style.dim(f'(commands are lowercase: "{word.lower()}")'))
            return
        command = next((found for table in self._tables() if (found := table.get(word)) is not None), None)
        if command is not None and line.argument and not command.usage:
            print(style.dim(f'("{word}" takes nothing after it, so the line was read as an expression)'))
            return
        if isinstance(error, NameError) and not line.argument and word.isidentifier():
            close = difflib.get_close_matches(word, self._known_words(), n=3, cutoff=0.75)
            if close:
                print(style.dim(f'(did you mean {style.choices(close, "or")}?)'))

    def _known_words(self) -> list[str]:
        """Command words in every mode, and the current mode's names (variables, functions), for "did you mean"."""
        words = {name for table in (self.commands, self.setting_commands) for name in table.names()}
        for table in self.mode_commands.values():
            words |= table.names()
        words |= set(self.mode.known_names())
        return sorted(word for word in words if word.isprintable())

    def handle(self, raw: str, *, label: str | None = None) -> bool:
        """Handle one line of input. Returns False if nothing was printed. Errors propagate to the caller.

        A line that changes the mode's state (its results, variables, sum) becomes a step "undo" can
        take back, whether or not it then failed part-way; label: what "undo" calls it (default: the line)."""
        with self._lock:
            line = ParsedLine.parse(raw)
            self._evaluated = line.text
            mode = self.mode
            before = mode.snapshot()
            shown = (mode.last_copy, mode.last_output)
            self._undoing = self._delegated = False
            try:
                return self._handle(line)
            finally:
                changed = not mode.same_state(before, mode.snapshot())
                stack = self.undo_steps[mode.name]
                delegated, self._delegated = self._delegated, False  # (the line it ran was the step)
                if not self._undoing and not delegated and self.settings.undo and changed:
                    stack.append(UndoStep(label or line.text, before, *shown))
                for steps in self.undo_steps.values():
                    del steps[: max(0, len(steps) - self.settings.undo)]
                if changed:
                    mode.state_changed()

    def _handle(self, line: ParsedLine) -> bool:
        if self.mode.pending_confirmation is not None:  # the answer to "are you sure?"
            action, self.mode.pending_confirmation = self.mode.pending_confirmation, None
            answer = line.text.lower()
            if answer in ('y', 'yes'):
                action()
                return True
            print(style.dim('(Cancelled)'))
            if answer in ('', 'n', 'no'):
                return True
        if not line.text:
            return False
        command = self._command_for(line)
        if command is not None:
            command.handler(line.argument)
            return True

        text, request = self.mode.split_request(line.text)  # "... as fraction", "as hex 8"
        if request is not None and not text.strip():  # on its own: the last result, shown that way
            state = self.mode.snapshot()
            try:
                output: Output | None = self.mode.redisplay(request)
            finally:
                self.mode.restore(state)  # showing a result again isn't a step for "undo"
        else:
            output = self.mode.evaluate(text, request)
        if output is None:
            return False  # a comment, or a result of None (e.g. from print(...))
        self._show(output)
        return True

    def _show(self, output: Output) -> None:
        """Print a result, remember it as the last one, and copy it if the clipboard setting is on."""
        print(output.text)
        self.mode.last_output = output
        if output.uncopyable is not None:
            self.mode.last_copy = None
        if output.copy is not None:
            self.mode.last_copy = output.copy
            if self.settings.clipboard:
                self._copy(output.copy, announce=False)

    # ----------------------------------------------------------------------------------------
    # The interactive prompt: status bar (#58), live preview (#56), colouring (#57)
    # ----------------------------------------------------------------------------------------

    def status_line(self) -> str:
        """The mode, what's worth knowing about its state and settings, and the undo steps."""
        items = [f'{self.mode.name} mode', *self.mode.status_items()]
        steps = len(self.undo_steps[self.mode.name])
        if steps:
            items.append(f'{steps} undo {style.plural(steps, "step")}')
        if not self.settings.preview:
            items.append('preview off')
        return '  ·  '.join(items)

    def preview(self, text: str) -> str | None:
        """What the line being typed would give, worked out without changing anything; None when it's
        incomplete, wrong, a command, or could do something (calc mode only previews safe lines).
        "convert 5 km to mi" previews 5 km to mi in convert mode.

        Called from a background thread. While a line is being handled there's no preview (it would be
        worked out with a mode or settings part-way through changing)."""
        if not self._lock.acquire(blocking=False):
            return None
        try:
            return self._preview(clean_input(text))
        finally:
            self._lock.release()

    def _preview(self, text: str) -> str | None:
        if not self.settings.preview or self.mode.pending_confirmation is not None or '\n' in text:
            return None
        line = ParsedLine.parse(text)
        if not line.text:
            return None
        mode = self.mode
        command = self._command_for(line)
        if command is not None:
            target = self._switch_target(line, command)
            if target is None:
                return None
            mode, line = self.modes[target], ParsedLine.parse(self._statement(line))
            if self._command_for(line, mode) is not None:
                return None
        try:
            rest, request = mode.split_request(line.text)
            shown = mode.preview(rest, request)
        except Exception:  # noqa: BLE001 - a line that fails just has no preview
            return None
        if shown is not None and len(shown) > PREVIEW_WIDTH:
            shown = shown[: PREVIEW_WIDTH - 1] + '…'  # it's one line at the bottom of the window
        return shown

    def highlight(self, text: str) -> Fragments:
        """`text` in colours: command words as commands, anything else as the mode reads it, and a display
        request at the end ("as fraction 16") as one."""
        line = ParsedLine.parse(text)
        command = self._command_for(line)
        if command is None:
            return self._highlight_in(self.mode, text)
        start = text.index(line.head)
        end = start + len(line.head)
        head: Fragments = [('', text[:start]), (lexing.COMMAND, line.head)]
        target = self._switch_target(line, command)
        if target is None:
            return lexing.merge([*head, ('', text[end:])])
        # "convert 5 km to mi" (or "mode convert 5 km to mi"): the rest as convert mode reads it
        start = end
        if line.head not in self._mode_words:  # "mode convert ...": the mode's name is part of the command
            start += len(text[end:]) - len(text[end:].lstrip()) + len(line.argument.split()[0])
        return lexing.merge([*head, ('', text[end:start]), *self._highlight_in(self.modes[target], text[start:])])

    def _highlight_in(self, mode: Mode, text: str) -> Fragments:
        try:
            rest, request = mode.split_request(text)
            if request is None:
                return mode.highlight(text)
            return lexing.merge([*mode.highlight(rest), *_request_fragments(text[len(rest) :])])
        except Exception:  # noqa: BLE001 - colouring must never get in the way of typing
            return lexing.plain(text)

    # ----------------------------------------------------------------------------------------
    # Completion
    # ----------------------------------------------------------------------------------------

    def suggestions(self, text: str, explicit: bool) -> list[Suggestion]:
        """Completions for the text before the cursor. explicit: Tab was pressed (see Mode.suggestions)."""
        words = text.split()
        switching = self._switch_prefix(text)
        if switching is not None:
            # "convert 5 km to " (or "mode convert 5 km to ") completes as convert mode would complete "5 km to "
            target, rest = switching
            return target.suggestions(rest, explicit) if rest or explicit else []

        typing_first_word = not words or (len(words) == 1 and not text[-1:].isspace())
        if typing_first_word:
            found = []
            if explicit:
                word = words[0] if words else ''
                found = matching(word, self._command_names())
            taken = {suggestion.text for suggestion in found}
            return found + [s for s in self.mode.suggestions(text, explicit) if s.text not in taken]

        typing_second_word = len(words) == 1 or (len(words) == 2 and not text[-1:].isspace())
        if typing_second_word:
            for table in self._tables():
                command = table.get(words[0])
                if command is not None and command.options is not None:
                    partial_word = '' if len(words) == 1 else words[1]
                    return matching(partial_word, command.options())
        return self.mode.suggestions(text, explicit)

    def _switch_prefix(self, text: str) -> tuple[Mode, str] | None:
        """For text being typed that switches modes and goes on ("convert 5 km to", "mode conv 5 km to"): the mode
        and the rest of the text (which may be empty, after a space). None for anything else."""
        words = text.split()
        if words and words[0] in self._mode_words:
            name, typed = self._mode_words[words[0]], words[:1]
        elif words[:1] == ['mode'] and len(words) > 1 and (found := self._mode_name(words[1])) is not None:
            name, typed = found, words[:2]
        else:
            return None
        if len(words) == len(typed) and not text[-1:].isspace():
            return None  # still typing the mode's name
        rest = text.lstrip()
        for word in typed:
            rest = rest[len(word) :].lstrip()
        if rest.startswith(_OPERATOR_STARTS) and self.mode.defines(words[0]):
            return None  # "time + 1", with a variable called time (see _command_for)
        return self.modes[name], rest

    def _command_names(self) -> list[tuple[str, str]]:
        names = []
        for table in self._tables():
            for command in table:
                names += [(word, command.summary) for word in command.names if word.isprintable()]
        return names

    def _help_topics(self) -> list[tuple[str, str]]:
        """Everything "help <topic>" knows: help's own topics, the modes, this mode's parts of the help, and every
        command and setting (another mode's too, since help on them works anywhere)."""
        topics = [
            ('all', 'all of the help'),
            *((name, summary) for name, (summary, _) in self._general_sections().items()),
        ]
        topics += [(name, mode.summary) for name, mode in self.modes.items()]
        topics += [(name, summary) for name, (summary, _) in self.mode.help_sections().items()]
        for table in [*self._tables(), *self.mode_commands.values()]:
            topics += [(command.name, command.summary) for command in table]
        for mode in self.modes.values():
            if mode is not self.mode:
                topics += [
                    (name, f'{summary} ({mode.name} mode)') for name, (summary, _) in mode.help_sections().items()
                ]
        return topics

    def _setting_options(self, setting: Setting) -> list[tuple[str, str]]:
        current = setting.show(self.settings)
        if not any(value == current for value, _ in setting.options):
            current = current.split()[0]  # "hex 8" is the "hex" option, with a number added
        options = [(value, f'{meta}  (current)' if value == current else meta) for value, meta in setting.options]
        if not options:  # (no menu pops up for a number setting such as prec, and "reset" alone shouldn't make one)
            return []
        return [*options, ('reset', f'back to the default ({setting.show(Settings())})')]

    # ----------------------------------------------------------------------------------------
    # Clipboard
    # ----------------------------------------------------------------------------------------

    def copy_last(self) -> None:
        """Copy the current mode's last result (Ctrl+C at the prompt, or "copy")."""
        text = self.mode.last_copy
        if text is None:
            self._nothing_to_copy()
            return
        self._copy(text, announce=True)

    def _nothing_to_copy(self) -> None:
        output = self.mode.last_output
        if output is not None and output.uncopyable is not None:
            print(style.dim(f'Nothing to copy: {output.uncopyable}'))
        else:
            print(style.dim('Nothing to copy yet'))

    def _copy(self, text: str, *, announce: bool) -> None:
        try:
            self._copier(text)
        except ClipboardError as error:
            detail = f': {error}' if self.settings.debug else ''
            print(style.problem(f'(could not copy to the clipboard{detail})'))
            return
        if announce:
            print(f'Copied {style.value(text)} to the clipboard')

    # ----------------------------------------------------------------------------------------
    # Modes
    # ----------------------------------------------------------------------------------------

    def print_intro(self, *, full: bool = True) -> None:
        """The mode's title and what it needs to say. In full (the first time a mode is shown), also how to get
        help and the settings that matter there."""
        mode = self.mode
        print(f'{style.heading(mode.title)} {style.dim(f"({mode.name} mode)")}')
        if full:
            print(f'Enter {style.cmd("help")} for help, or {style.cmd("settings")} to see every setting')
            groups = (GENERAL, mode.settings_group)
            in_scope = [s for s in _alphabetical(SETTINGS) if s.group in groups or s.name in mode.extra_settings]
            shown = [f'{style.name(s.name)} {style.value(s.show(self.settings))}' for s in in_scope]
            print(f'Settings: {", ".join(shown)}')
            self._introduced.add(mode.name)
        for line in mode.status():
            print(line)

    def switch(self, name: str, *, statement: bool = False) -> None:
        """Switch to the mode called `name`. statement: a line will be run there straight away, so only its title
        is shown, and no number is carried over to the prompt."""
        if self.mode is self.modes[name]:
            print(f'Already in {style.value(name)} mode')
            return
        before, self.mode = self.mode, self.modes[name]
        if statement:
            print(f'{style.heading(self.mode.title)} {style.dim(f"({name} mode)")}')
            return
        self.prefill = self._carried_number(before, self.mode)
        self.print_intro(full=name not in self._introduced)

    def _carried_number(self, before: Mode, after: Mode) -> str:
        """#62: switching to calc mode, or from calc to convert mode, starts the new prompt with the last result's
        number, at full precision, when it was a single plain number."""
        if before.last_output is None:
            return ''
        if after.name != 'calc' and {before.name, after.name} != {'calc', 'convert'}:
            return ''
        value = before.last_output.value
        if isinstance(value, bool) or not isinstance(value, (Decimal, int, float, Fraction)):
            return ''
        # (math.isfinite would turn a Decimal into a float first, and 1E+400 is too large for one)
        if isinstance(value, Decimal) and not value.is_finite():
            return ''
        if isinstance(value, float) and not math.isfinite(value):
            return ''
        return raw_text(value, self.settings.precision) + ' '

    def _switch_command(self, name: str, argument: str) -> None:
        """ "convert" switches to convert mode; "convert 600C to F" switches and runs "600C to F" there."""
        statement = argument.strip()
        if not statement:
            self.switch(name)
            return
        typed = self._evaluated
        if self.mode is not self.modes[name]:
            self.switch(name, statement=True)
        try:
            self.handle(statement, label=typed)  # a line of its own in that mode, and its own step for undo
        finally:
            self._delegated = True

    def _mode_command(self, argument: str) -> None:
        if not argument:
            print(f'Mode is currently {style.value(self.mode.name)}')
            rows = [
                [
                    style.cmd(name),
                    mode.summary + (style.dim(f' (also {style.choices(mode.aliases)})') if mode.aliases else ''),
                ]
                for name, mode in self.modes.items()
            ]
            print('\n'.join(style.table(rows)))
            return
        word, _, statement = argument.strip().partition(' ')
        name = self._mode_name(word)
        if name is None:
            raise CalcError(f'Unknown mode "{word}": choose {style.choices(self.modes)}')
        self._switch_command(name, statement)

    def _mode_name(self, word: str) -> str | None:
        """The mode `word` names, by its name or an alias ("conv"), or None."""
        word = word.strip().lower()
        return next((name for name, mode in self.modes.items() if word == name or word in mode.aliases), None)

    # ----------------------------------------------------------------------------------------
    # Settings
    # ----------------------------------------------------------------------------------------

    def _setting_command(self, setting: Setting, argument: str) -> None:
        if not argument:
            print(f'{setting.label} is currently {style.value(setting.describe_value(self.settings))}')
            return
        resetting = argument.strip().lower() == 'reset'
        if resetting:
            setting.reset(self.settings)
        else:
            setting.change(self.settings, argument)
        note = ' ' + style.dim('(the default)') if resetting else ''
        print(f'{setting.label} is now {style.value(setting.describe_value(self.settings))}{note}')
        self._save([setting])

    def _save(self, changed: Iterable[Setting] | None = None) -> None:
        if self.store is None:
            return
        try:
            self.store.save(self.settings, changed)
        except OSError as error:
            print(style.problem(f'(could not save settings to {self.store.path}: {error.strerror or error})'))

    def _settings_command(self, argument: str) -> None:
        word = argument.strip().lower()
        if word == 'reset':
            self._reset_settings()
        elif word:
            raise CalcError(f'Unknown option "{argument}": enter "settings" or "settings reset"')
        else:
            self._show_settings()

    def _reset_settings(self) -> None:
        """Ask first, listing what would change, so the old values can be typed back in."""
        defaults = Settings()
        changed = [s for s in SETTINGS if s.show(self.settings) != s.show(defaults)]
        if not changed:
            print('Every setting is already at its default')
            return
        listed = ', '.join(f'{s.name} {s.show(self.settings)}' for s in changed)

        def reset() -> None:
            for field in fields(Settings):
                setattr(self.settings, field.name, getattr(defaults, field.name))
            if self.store is not None:
                try:
                    self.store.clear()
                except OSError as error:
                    print(style.problem(f'(could not delete {self.store.path}: {error.strerror or error})'))
            print(f'Every setting is now back to its default {style.dim(f"(they were: {listed})")}')

        print(f'Put every setting back to its default? These would change: {listed}')
        print(f'Enter "y" to confirm {style.dim("(anything else cancels)")}')
        self.mode.pending_confirmation = reset

    def _show_settings(self) -> None:
        # one table, so the columns line up across groups; one-cell rows are headings
        rows: list[list[str]] = []
        for group in dict.fromkeys(setting.group for setting in SETTINGS):
            if rows:
                rows.append([''])
            rows.append([style.heading(f'{group} settings')])
            rows += [
                [f'    {style.name(s.name)}', style.value(s.show(self.settings)), s.summary]
                for s in _alphabetical(SETTINGS)
                if s.group == group
            ]
        print('\n'.join(style.table(rows, indent=0)))
        print()
        print(
            f'Change one with {style.cmd("<setting> <value>")}, e.g. {style.cmd("prec 50")}, or put it back'
            f' to its default with {style.cmd("<setting> reset")}.'
        )
        if self.store is not None:
            print(f'Changes are saved automatically, in {style.module(self.store.path)}')

    # ----------------------------------------------------------------------------------------
    # Help
    # ----------------------------------------------------------------------------------------

    def _help(self, argument: str) -> None:
        topic = argument.strip().lower()
        if not topic:
            self._help_overview()
        elif topic in _HELP_ALL:
            self._help_all()
        else:
            self._help_topic(topic)

    def _help_overview(self) -> None:
        """One screen: the mode's introduction and the topics its help is in, then where everything else is.
        (A mode whose help is short has it all shown here.)"""
        c, h = style.cmd, style.heading
        sections = self.mode.help_sections()
        lines = self.mode.help_intro() if sections else self.mode.help_lines()
        if sections:
            lines += ['', h('Help topics') + style.dim(' (enter "help <topic>")')]
            lines += style.table([[c(f'help {name}'), summary] for name, (summary, _) in sections.items()])
        here = ', '.join(command.name for command in self.mode_commands[self.mode.name])
        general = [command.name for command in self.commands if command.name not in self._mode_words]
        lines += [
            '',
            h('Everywhere'),
            *style.table(
                [
                    [c('help all'), 'all of the help at once'],
                    [c('help as'), 'showing a result another way: "as fraction", "as hex 8", ...'],
                    [c('help keys'), 'the keys at the prompt, the preview and the status bar'],
                    [c('help general'), 'the commands in every mode'],
                    [c('help <name>'), 'one command, setting or mode, e.g. "help prec" or "help convert"'],
                    [c('settings'), 'every setting, with its current value'],
                    [
                        c('<mode> [line]'),
                        f'switch modes ({", ".join(self.modes)}), and run a line there if one follows',
                    ],
                ]
            ),
            *([f'Commands here: {here}'] if here else []),
            f'Commands everywhere: {", ".join(general)}',
        ]
        print('\n'.join(lines).rstrip())

    def _general_sections(self) -> dict[str, tuple[str, list[str]]]:
        """The parts of the help that are the same in every mode."""
        c = style.cmd
        display = [
            f'{style.heading("Showing a result another way")} {style.dim("(in every mode)")}',
            f'End a line with {c("as fraction")}, {c("as fraction 16")} (to the nearest 1/16), {c("as hex")},'
            f' {c("as hex 8")} (zero-padded), {c("as bin")}',
            f'or {c("as dec")} ({c("in")} works as well as {c("as")}). On its own, {c("as fraction")} shows the last'
            ' result again that way.',
            f'A denominator is kept as given ({c("0.5 as fraction 16")} is 8/16); add {c("reduce")} to reduce it'
            f' ({c("0.5 as fraction 16 reduce")} is 1/2).',
            f'{c("/")} is short for {c("fraction")}: {c("as /")}, {c("as / 16")}, {c("in /16 reduce")}.',
            f'{c("as eng")} shows engineering form with an SI prefix (7.05k, 220n), {c("as sci")} scientific'
            f' notation (1.23456E+5), and {c("as %")} (or {c("as percent")}) a percentage (0.125 is 12.5%).',
            f'Only the display changes: {c("ans")}, variables and {c("copy raw")} keep the full value.'
            f' {c("places 2")} and {c("width 32")}',
            'are settings that do the same for every result. In calc mode, "in dec" is Python\'s "in" when dec is',
            'a variable of yours, and anything after a "#" is a comment; "as" always works.',
        ]
        keys = [
            style.heading('Keys'),
            *style.table(
                [
                    ['Up / Down', 'previous / next line (history is kept between sessions); with something'],
                    ['', 'typed, only the lines that start with it'],
                    ['Ctrl+R', 'search back through the history (Enter takes the line found)'],
                    ['Tab', 'complete a name, command, unit, ...'],
                    ['', f'after {c("format ")}, {c("help ")}, a fuse type, a number in convert mode, etc. a menu of'],
                    ['', 'choices opens by itself: Up/Down picks one, Enter runs the line'],
                    ['Ctrl+C', "copy the last result (what you're typing stays)"],
                    ['Ctrl+Z', 'undo typing; Ctrl+W deletes the word before the cursor'],
                    ['Ctrl+D', f'on an empty line, leave the calculator (as {c("exit")} does)'],
                ]
            ),
            "While you type, the line below shows what it would give (calc mode previews only lines that can't",
            'change anything, and above 1,000 digits of precision only those without function calls or fractional',
            f'powers, which could take seconds; {c("preview off")} turns it off). The status bar under that shows the',
            'mode and its settings.',
            'Pasting several lines runs each in turn; a line ending with an operator or an open bracket goes on to',
            'the next. A line break at the end of what you paste (Excel puts one after a cell) is dropped.',
        ]
        commands = [
            f'{style.heading("General commands")} {style.dim("(in every mode)")}',
            *_command_rows(self.commands),
        ]
        settings = [
            f'{style.heading("Settings")} {style.dim("(in every mode; enter one on its own to see its value)")}',
            *_command_rows(sorted(self.setting_commands, key=lambda command: command.name)),
            f'Any setting followed by {style.cmd("reset")} puts it back to its default: {style.cmd("places reset")}.',
            f'{style.cmd("settings")} lists them with their values, and {style.cmd("settings reset")} puts them all'
            ' back (after asking).',
            'Settings are saved as soon as they change, and used again next time.',
        ]
        return {
            'as': ('showing a result another way: "as fraction", "as hex 8", ...', display),
            'keys': ('the keys at the prompt, the preview and the status bar', keys),
            'general': ('the commands in every mode', commands),
            'settings': ('every setting', settings),
        }

    def _help_all(self) -> None:
        general = self._general_sections()
        lines = self.mode.help_lines()
        for name in ('as', 'general', 'settings', 'keys'):
            lines += ['', *general[name][1]]
        lines += ['', style.dim('"help <topic>" shows one part: "help" lists the topics')]
        print('\n'.join(lines))

    def _help_topic(self, topic: str) -> None:  # noqa: PLR0912 - one branch for each kind of topic
        if (mode := self._mode_name(topic)) is not None:
            print('\n'.join(self.modes[mode].help_lines()))
            return
        shown = False
        if topic in (sections := self.mode.help_sections()):
            print('\n'.join(sections[topic][1]))
            shown = True
        elif topic in (general := self._general_sections()):
            print('\n'.join(general[topic][1]))
            return
        setting = find_setting(topic)
        here = next((found for table in self._tables() if (found := table.get(topic)) is not None), None)
        if here is not None:
            if shown:
                print()
            print('\n'.join(_command_rows([here], indent=0)))
            if setting is not None:
                current = style.value(setting.describe_value(self.settings))
                print(f'{setting.label} is currently {current}')
                if setting.options:
                    print('\n'.join(style.table([[style.cmd(v), d] for v, d in setting.options])))
            return
        if shown:
            return
        # a command of other modes ("help sum" in convert mode): each one, with the mode it's in
        elsewhere = [(name, found) for name, table in self.mode_commands.items() if (found := table.get(topic))]
        if elsewhere:
            for index, (name, command) in enumerate(elsewhere):
                if index:
                    print()
                print('\n'.join(_command_rows([command], indent=0)))
                print(style.dim(f'(only in {name} mode)'))
            return
        for other in self.modes.values():
            if topic in (sections := other.help_sections()):
                print('\n'.join(sections[topic][1]))
                print(style.dim(f'(from {other.name} mode\'s help: enter "{other.name}" to switch to it)'))
                return
        raise CalcError(f'No help on "{topic}": "help" lists the topics, or try a command, setting or mode name')

    # ----------------------------------------------------------------------------------------
    # Small commands
    # ----------------------------------------------------------------------------------------

    def _copy_command(self, argument: str) -> None:
        """#64: "copy", "copy raw", "copy formatted"."""
        variant = argument.strip().lower()
        if not variant:
            self.copy_last()
            return
        if variant not in ('raw', 'formatted'):
            raise CalcError(f'Expected "copy", "copy raw" or "copy formatted", not "copy {argument}"')
        output, text = self.mode.last_output, self.mode.last_copy
        if text is None:
            self._nothing_to_copy()
            return
        if output is not None and output.copy == text:  # (else what "copy" copies came from a command)
            if variant == 'raw' and output.raw is not None:
                text = output.raw
            elif variant == 'formatted':
                lines = [line for line in style.strip_ansi(output.text).splitlines() if not line.startswith('(')]
                text = '\n'.join(lines) or text
        self._copy(text, announce=True)

    def _clear_screen(self, _argument: str) -> None:
        # clear the screen and the scrollback, and go home (colorama has enabled these in Windows consoles)
        print('\x1b[2J\x1b[3J\x1b[H', end='', flush=True)
        self._quiet = True

    def _exit(self, _argument: str) -> None:
        self.running = False


_REQUEST_TAIL_PAT: Final = re.compile(
    r'(?P<space>\s+)|(?P<comment>#.*)|(?P<number>\d+)|(?P<word>\w+|/|%)|(?P<other>.)'
)


def _request_fragments(text: str) -> Fragments:
    """A display request at the end of a line ("as fraction 16"), and any comment after it, coloured."""
    styles = {'comment': lexing.COMMENT, 'number': lexing.NUMBER, 'word': lexing.KEYWORD}
    return [(styles.get(m.lastgroup or '', ''), m.group()) for m in _REQUEST_TAIL_PAT.finditer(text)]


def _alphabetical(settings: Iterable[Setting]) -> list[Setting]:
    return sorted(settings, key=lambda setting: setting.name)


def _command_rows(commands: Iterable[Command], indent: int = 4) -> list[str]:
    rows = []
    for command in commands:
        summary = command.summary
        if command.aliases:
            summary += ' ' + style.dim(f'(also {style.choices(command.aliases)})')
        rows.append([style.cmd(command.signature), summary])
    return style.table(rows, indent=indent)


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if '--test' in args:
        return _run_tests()
    store = SettingsStore.default()
    settings = Settings()
    try:
        warnings = store.load(settings)
    except Exception as error:  # noqa: BLE001 - load() reports problems itself; this is a last resort
        settings = Settings()
        warnings = [f'Could not load the saved settings ({type(error).__name__}: {error}), so the defaults are in use']
    App(settings, store=store).run(startup_warnings=warnings)
    return 0


def _run_tests() -> int:
    """Run the test suite. The tests ship with the source, not with an installed package."""
    tests = Path(__file__).resolve().parents[2] / 'tests'
    if not (tests / 'conftest.py').is_file():
        print('The tests are only available in a copy of the source code (they are not installed with the')
        print('package). From the folder containing "tests", run: python -m pytest')
        return 1
    try:
        import pytest  # noqa: PLC0415 - only needed here
    except ImportError:
        print('The tests need pytest: pip install pytest')
        return 1
    return int(pytest.main([str(tests), '-q']))


__all__ = ['App', 'PlainReader', 'clean_input', 'main', 'pasted_lines']
