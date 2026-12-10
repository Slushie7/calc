"""Reading a line of input with prompt_toolkit: history, Tab completion and pop-up option menus.

    Up / Down        previous / next line in the history (kept between sessions), or move through
                     the pop-up menu while it's open; the highlighted option is put into the line.
                     With something typed, only lines starting with it are offered (#59)
    Ctrl+R           search back through the history for lines containing what you type
    Tab              complete what's being typed (names, commands, units, ...)
    Enter            run the line, including whatever option is highlighted
    Escape           close the menu
    Ctrl+C           copy the last result, leaving the line being typed as it is (the app does the copying)
    Ctrl+Z           undo the last change to the line, as in other Windows programs
    Ctrl+W           delete the word before the cursor (prompt_toolkit's own binding)
    Ctrl+D           on an empty line, leave the calculator (prompt_toolkit's own binding)

These used to differ: Ctrl+Z and Ctrl+W left the calculator at once, losing every variable, and Ctrl+C
threw away the line being typed.

Text pasted in arrives in one piece (bracketed paste; prompt_toolkit detects pastes in a Windows console
too). A line break at its end is dropped, so a cell copied from Excel ("12.5\r\n") can be followed by
"* 2" on the same line.

The menu also opens by itself wherever the choices form a short, fixed list: after a setting's
name ("format "), after "help ", after a fuse type, after a number in convert mode, and so on.

Below the line sit two more: the live preview of what the line would give (#56), worked out on a
background thread a moment after typing stops, and the status bar (#58). The line is coloured as
the mode reads it (#57).

This module imports prompt_toolkit at the top; the app falls back to plain input() if that fails.
"""

import os
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from prompt_toolkit import PromptSession
from prompt_toolkit.application import run_in_terminal
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.completion import CompleteEvent, Completer, Completion
from prompt_toolkit.document import Document
from prompt_toolkit.filters import to_filter
from prompt_toolkit.formatted_text import ANSI, FormattedText, StyleAndTextTuples
from prompt_toolkit.history import FileHistory, History, InMemoryHistory
from prompt_toolkit.input import Input
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from prompt_toolkit.keys import Keys
from prompt_toolkit.lexers import Lexer
from prompt_toolkit.output import Output
from prompt_toolkit.styles import Style

from . import lexing
from .completion import Suggestion
from .lexing import Fragments

type SuggestionSource = Callable[[str, bool], list[Suggestion]]
type Highlighter = Callable[[str], Fragments]

PREVIEW_DELAY: Final = 0.15  # seconds after typing stops before the preview is worked out
# How often the status bar is redrawn while nothing is typed, so time mode's clock in it keeps time.
# (prompt_toolkit otherwise only redraws on a key press.)
STATUS_REFRESH: Final = 5.0

_STYLE = Style.from_dict(
    {
        'completion-menu': 'bg:#303030 #d0d0d0',
        'completion-menu.completion.current': 'bg:#008787 #ffffff bold',
        'completion-menu.meta.completion': 'bg:#262626 #8a8a8a',
        'completion-menu.meta.completion.current': 'bg:#005f5f #e4e4e4',
        'bottom-toolbar': 'noreverse bg:default #8a8a8a',
        'bottom-toolbar preview': '#d7af00',
        'bottom-toolbar status': 'bg:#262626 #bcbcbc',
        **lexing.STYLES,
    }
)


class _Completer(Completer):
    def __init__(self, suggest: SuggestionSource) -> None:
        self._suggest = suggest

    def get_completions(self, document: Document, complete_event: CompleteEvent) -> Iterator[Completion]:
        for suggestion in self._suggest(document.text_before_cursor, complete_event.completion_requested):
            yield Completion(suggestion.text, start_position=-suggestion.replace, display_meta=suggestion.meta)


class _Lexer(Lexer):
    def __init__(self, highlight: Highlighter) -> None:
        self._highlight = highlight

    def lex_document(self, document: Document) -> Callable[[int], StyleAndTextTuples]:
        lines = document.lines

        def line(number: int) -> StyleAndTextTuples:
            try:
                return list(self._highlight(lines[number]))
            except Exception:  # noqa: BLE001 - colouring must never break typing
                return list(lexing.plain(lines[number]))

        return line


class Previewer:
    """Works out the live preview on a background thread, so typing never waits for it.

    Only one line is worked out at a time. A result is kept with the text it was for, and shown
    only while the line still says exactly that, so a result that's out of date is dropped.
    """

    def __init__(self, compute: Callable[[str], str | None], on_result: Callable[[], None], delay: float) -> None:
        self._compute = compute
        self._on_result = on_result
        self._delay = delay
        self._lock = threading.Lock()
        self._wanted = ''  # the latest text a preview was asked for
        self._result: tuple[str, str | None] = ('', None)  # the last one worked out, and what it was for
        self._busy = False
        self._timer: threading.Timer | None = None

    def request(self, text: str) -> None:
        with self._lock:
            self._wanted = text
            if self._timer is not None:
                self._timer.cancel()
            self._timer = threading.Timer(self._delay, self._work)
            self._timer.daemon = True
            self._timer.start()

    def _work(self) -> None:
        with self._lock:
            if self._busy:
                return  # the line being worked out will pick up the newer text when it's done
            self._busy = True
        while True:
            with self._lock:
                text = self._wanted
            try:
                result = self._compute(text) if text.strip() else None
            except Exception:  # noqa: BLE001 - no preview, rather than a crash on a background thread
                result = None
            with self._lock:
                self._result = (text, result)
                if text == self._wanted:
                    self._busy = False
                    break
        self._on_result()

    def current(self, text: str) -> str | None:
        """The preview for `text`, if it has been worked out (and isn't stale)."""
        with self._lock:
            done, result = self._result
        return result if done == text else None

    def wait(self, timeout: float = 5.0) -> None:
        """For tests: until the preview asked for last has been worked out."""
        deadline = threading.Event()
        for _ in range(int(timeout / 0.01)):
            with self._lock:
                if not self._busy and self._result[0] == self._wanted:
                    return
            deadline.wait(0.01)


MAX_HISTORY: Final = 10_000  # entries kept in the history file


def trim_history(path: Path, keep: int = MAX_HISTORY) -> None:
    """Keep only the last `keep` entries of a prompt_toolkit history file, which otherwise grows forever
    (and is read in full at every start).

    Each entry is a "# <timestamp>" line followed by "+<text>" lines (several for a pasted block),
    with a blank line between entries.
    """
    try:
        text = path.read_text(encoding='utf-8')
    except OSError, UnicodeError:
        return
    lines = text.splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines) if line.startswith('#')]
    if len(starts) <= keep:
        return
    first = starts[-keep]
    # a blank line normally precedes each entry; keep the file starting the way prompt_toolkit writes it
    while first > 0 and not lines[first - 1].strip():
        first -= 1
    temporary = path.with_name(path.name + '.tmp')
    try:
        temporary.write_text(''.join(lines[first:]), encoding='utf-8')
        os.replace(temporary, path)
    except OSError:
        return  # trimming is only housekeeping


def _history(path: Path | None) -> History:
    if path is None:
        return InMemoryHistory()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(exist_ok=True)
    except OSError:
        return InMemoryHistory()  # can't keep history on disk; still have it for this session
    trim_history(path)
    return FileHistory(str(path))


def pasted_text(data: str) -> str:
    """Text that was pasted, as it goes into the line: line breaks as "\\n", and none at the end."""
    return data.replace('\r\n', '\n').replace('\r', '\n').rstrip('\n')


def _key_bindings(copy: Callable[[], None] | None) -> KeyBindings:
    bindings = KeyBindings()

    @bindings.add('c-z')
    def _undo(event: KeyPressEvent) -> None:
        event.current_buffer.undo()

    @bindings.add(Keys.BracketedPaste)
    def _paste(event: KeyPressEvent) -> None:
        event.current_buffer.insert_text(pasted_text(event.data))

    if copy is not None:

        @bindings.add('c-c')
        def _copy(event: KeyPressEvent) -> None:
            del event
            run_in_terminal(copy)  # prints "Copied ..." above the prompt, and redraws it with the line intact

    return bindings


@dataclass(frozen=True)
class Hooks:
    """What the prompt asks the app for as you type."""

    status: Callable[[], str] | None = None  # the status bar's text (#58)
    preview: Callable[[str], str | None] | None = None  # what a line would give (#56); on a background thread
    highlight: Highlighter | None = None  # a line split into styled fragments (#57)
    copy: Callable[[], None] | None = None  # copies the last result (Ctrl+C); None: Ctrl+C is KeyboardInterrupt
    preview_delay: float = PREVIEW_DELAY


class PromptReader:
    """Reads lines with prompt_toolkit. `console_input` and `console_output` are for tests."""

    def __init__(
        self,
        suggest: SuggestionSource,
        history_path: Path | None,
        hooks: Hooks | None = None,
        *,
        console_input: Input | None = None,
        console_output: Output | None = None,
    ) -> None:
        hooks = hooks or Hooks()
        status, preview, highlight = hooks.status, hooks.preview, hooks.highlight
        self._status = status
        self.previewer = Previewer(preview, self._redraw, hooks.preview_delay) if preview is not None else None
        self._session: PromptSession[str] = PromptSession(
            history=_history(history_path),
            completer=_Completer(suggest),
            complete_while_typing=True,
            key_bindings=_key_bindings(hooks.copy),
            style=_STYLE,
            lexer=_Lexer(highlight) if highlight is not None else None,
            bottom_toolbar=self._toolbar if status is not None or preview is not None else None,
            refresh_interval=STATUS_REFRESH if status is not None else 0,
            input=console_input,
            output=console_output,
        )
        # Up and Down offer only history lines starting with what's typed (#59). This is set on the
        # buffer rather than the session, where it would turn off the menu that pops up as you type;
        # while the menu is open, Up and Down still move through it.
        self._session.default_buffer.enable_history_search = to_filter(True)
        if self.previewer is not None:
            self._session.default_buffer.on_text_changed += self._text_changed

    def _text_changed(self, buffer: Buffer) -> None:
        if self.previewer is not None:
            self.previewer.request(buffer.text)

    def _redraw(self) -> None:
        app = self._session.app
        if app.is_running:
            app.invalidate()

    def _toolbar(self) -> FormattedText:
        return self.toolbar_for(self._session.default_buffer.text)

    def toolbar_for(self, text: str) -> FormattedText:
        """Two lines: the preview of `text` (or nothing, until it's worked out), then the status bar."""
        shown = self.previewer.current(text) if self.previewer is not None else None
        fragments = [('class:preview', f' {shown}' if shown else ' '), ('', '\n')]
        if self._status is not None:
            try:
                fragments.append(('class:status', f' {self._status()} '))
            except Exception:  # noqa: BLE001 - the status bar must never break the prompt
                fragments.append(('class:status', ' '))
        return FormattedText(fragments)

    def read(self, prompt: str, default: str = '') -> str:
        """Read one line, starting with `default` already typed. Raises EOFError (Ctrl+D on an empty line), or
        KeyboardInterrupt for Ctrl+C when no copy hook was given."""
        return self._session.prompt(ANSI(prompt), default=default)
