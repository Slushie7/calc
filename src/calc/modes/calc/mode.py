"""Calc mode: the Decimal-precision expression calculator."""

import datetime as dt
import inspect
import math
import re
import types
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Any, ClassVar, Final

from ... import style
from ...commands import Command
from ...completion import Suggestion, current_word, matching
from ...display import Request, Shown, find_request, raw_text
from ...errors import CalcError
from ...lexing import Fragments
from ...numbers import MAX_INT_DIGITS
from ...persistence import data_directory
from ...settings import CALC, Settings, SuffixMode, show_places
from ...style import plural
from ..base import (
    SUM_COMMAND_USAGE,
    Mode,
    Output,
    is_sum_stats,
    sum_added,
    sum_list,
    sum_stats_line,
    sum_status,
    sum_toggled,
    total_line,
)
from . import mathlib
from .engine import RESERVED_NAMES, Evaluator, State, Value
from .imports import Imported, is_import
from .lexer import highlight_calc
from .numfmt import format_number, format_value, show_value
from .operators import RunningTotal
from .preview import NOT_PREVIEWED
from .rewrite import SUFFIX_TABLES, has_double_factorial
from .saves import Encoded, SavedSet, SaveStore, Unsaveable, decode, encode
from .tokenizer import comment_start

AUTOSAVE_NAME: Final = 'autosave'  # %APPDATA%\\calc\\autosave.json, kept apart from the sets you save yourself


@dataclass(frozen=True)
class Example:
    """An example in the help text. Every one is checked by the test suite."""

    source: str
    result: str
    note: str = ''
    settings: dict[str, Any] = field(default_factory=dict)  # setting overrides it needs
    setup: tuple[str, ...] = ()  # lines evaluated before it


LITERAL_EXAMPLES: Final = (
    Example('1e5', '100000', 'scientific notation'),
    Example('2.5e-3', '0.0025'),
    Example('1_000_000', '1000000', 'underscores group digits'),
    Example('5.', '5', 'a trailing point'),
    Example('0xFF', '255', 'hexadecimal'),
    Example('0b1010', '10', 'binary'),
)

SUFFIX_EXAMPLES: Final = (
    Example('4.7k + 330', '5030', 'metric', {'suffixes': 'metric'}),
    Example('2.2u', '0.0000022', 'metric: micro', {'suffixes': 'metric'}),
    Example('13 + 202.2k + 1m', '1202213', 'financial: m is million', {'suffixes': 'financial'}),
)

PERCENT_EXAMPLES: Final = (
    Example('3%+1', '1.03', 'a percentage: nothing follows the "%"'),
    Example('1/50%', '2', 'a percentage'),
    Example('10%-3', '-2.9', "a percentage: a sign isn't an operand, so this is 10% minus 3"),
    Example('10%3', '1', 'modulo: an operand follows the "%"'),
    Example('10 % -3', '-2', "modulo; the result takes the divisor's sign, as in Python"),
    Example('10 mod 3', '1', '"mod" between two operands is always modulo'),
)

MATH_EXAMPLES: Final = (
    Example('sqrt(2)', '1.414213562373095048801688724', 'full precision'),
    Example('log(1000, 10)', '3', 'full precision, any base'),
    Example('factorial(20)', '2432902008176640000'),
    Example('sin(1)', '0.8414709848078965066525023216', 'full precision; trig uses radians'),
    Example('cos(pi)', '-1'),
    Example('gamma(0.5)', '1.7724538509055159', 'float precision: shown with "≈" in front'),
    Example('round(2.675, 2)', '2.68', 'exact (a float would give 2.67); ties go to the even digit'),
    Example('-7 // 2', '-4', 'floor division, as in Python'),
    Example('hex(255)', '0xff', 'whole Decimals work where Python insists on ints'),
    Example('[10, 20, 30][1]', '20', 'including as list indexes'),
    Example('0xF0 | 0x0F', '255', 'bitwise operators work on whole numbers'),
    Example('1 << 10', '1024'),
)

VARIABLE_EXAMPLES: Final = (
    Example('-5 + 6', '1', 'a leading minus is just a negative number'),
    Example('-= 4', '6', 'after a result of 10: ans - 4', setup=('10',)),
    Example('*= 3', '30', 'after a result of 10: ans * 3', setup=('10',)),
    Example('x += 1', '3', 'after "x = 2"', setup=('x = 2',)),
)

COMMA_EXAMPLES: Final = (
    Example('1,234,567 * 2', '2,469,134', '', {'commas': True}),
    Example('max(1,234)', '234', 'argument separator inside a call', {'commas': True}),
    Example('2*(1,000+5)', '2,010', 'grouping inside plain brackets', {'commas': True}),
)

FORMAT_EXAMPLES: Final = (
    Example('45', '0b00101101', 'after "format bin 8"', {'display_format': 'bin', 'pad': 8}),
    Example('255', '0xFF', 'after "format hex"', {'display_format': 'hex'}),
    Example('4700 * 1.5', '7.05k', 'after "format eng"', {'display_format': 'eng'}),
    Example('1/4.7k', '212.7659574468085106382978723u', 'after "format eng"', {'display_format': 'eng'}),
    Example('2**100', '1.267650600228229401496703205E+30', 'more integer digits than the precision'),
    Example('0.1 + 0.2', '0.30000000000000004', 'after "decimal off"', {'decimal': False}),
)

EXACT_LITERAL: Final = "Decimal('1.23456789012345678901234567890123')"
FSTRING_EXAMPLE: Final = "f'{0.1 + 0.2}'"

# what looks like a date (5/16/26) or a time of day (9:30, 9am) to calc mode, which can't use them
_DATE_PAT: Final = re.compile(r'(?<![\w.])\d{1,2}/\d{1,2}/(?:\d{2}|\d{4})(?![\w.])')
_TIME_PAT: Final = re.compile(r'(?<![\w.])\d{1,2}:\d{2}(?!\d)|\b\d{1,2}\s*[ap]\.?m\b', flags=re.IGNORECASE)

# (call, result, what it does) for the help; every one is checked by the tests
BIT_HELPERS: Final = (
    ('bit(3) | bit(5)', '40', 'bit(n) is 1 << n, for building masks'),
    ('bits(0x29)', '[5, 3, 0]', 'which bits are set, highest first'),
    ('field(0xA5, 4, 7)', '10', 'bits 4 to 7, as a number'),
    ('setfield(0xA5, 4, 7, 3) as hex', '0x35', 'bits 4 to 7 replaced by 3'),
    ('bswap16(0x1234) as hex', '0x3412', 'bytes reversed; also bswap32 and bswap64'),
    ('signed(0xFFF6, 16)', '-10', "read as a 16-bit two's-complement number"),
    ('unsigned(-10, 16)', '65526', 'the reverse'),
)

ALL_EXAMPLES: Final = (
    LITERAL_EXAMPLES
    + SUFFIX_EXAMPLES
    + PERCENT_EXAMPLES
    + MATH_EXAMPLES
    + VARIABLE_EXAMPLES
    + COMMA_EXAMPLES
    + FORMAT_EXAMPLES
)


class CalcMode(Mode):
    name: ClassVar[str] = 'calc'
    title: ClassVar[str] = 'Scientific Calculator'
    summary: ClassVar[str] = 'a Decimal-precision expression calculator'
    settings_group: ClassVar[str | None] = CALC

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self.engine = Evaluator(settings)
        self.saves = SaveStore(data_directory() / 'vars')  # for "save" and "load"
        self.autosaves = SaveStore(data_directory())  # for the autosave setting
        self._explained_double_factorial = False  # "3!!" is explained the first time it's used

    @property
    def prompt(self) -> str:
        return 'sum >>> ' if self.engine.sum_mode else '>>> '

    def commands(self) -> Sequence[Command]:
        return (
            Command(
                ('sum',),
                'turn sum mode (a running total of results) on or off; "sum stats on|off": show its count, mean,'
                ' min and max',
                self._toggle_sum,
                SUM_COMMAND_USAGE,
                takes=is_sum_stats,
            ),
            Command(('reset',), 'forget all variables and previous results', self._reset),
            Command(('list',), "list the sum's entries, with the running total after each", self._list),
            Command(('vars',), 'list your variables, or remove them all with "vars clear"', self._vars, '[clear]'),
            Command(('del',), 'remove variables', self._del, 'NAME [NAME ...]'),
            Command(('save',), 'save your variables under a name', self._save, 'NAME'),
            Command(('load',), 'add saved variables to the current ones', self._load, 'NAME'),
            Command(
                ('saves',),
                'list saved variables; "saves delete NAME" deletes a set, "saves clear" all of them',
                self._saves,
                '[delete NAME|clear]',
            ),
            Command(('delete',), 'delete a set of saved variables (after asking)', self._delete, 'NAME'),
        )

    def status(self) -> list[str]:
        if self.engine.sum_mode:
            return sum_status(self._total())
        return []

    # ----------------------------------------------------------------------------------------
    # Commands
    # ----------------------------------------------------------------------------------------

    def _total(self) -> str:
        return format_number(self.engine.sum_total, self.settings)

    def _toggle_sum(self, argument: str) -> None:
        if self.sum_stats_command(argument):
            return
        stats = self._stats_line()  # the finished sum's, before toggle_sum starts a new one
        enabled = self.engine.toggle_sum()
        print(sum_toggled(enabled, 'number', self._total()))
        if not enabled:
            if stats is not None:
                print(stats)
            self.last_copy = self._total()

    def _stats_line(self) -> str | None:
        """The sum's count, mean, min and max, when "sum stats" is on and there are entries."""
        stats = self.engine.sum_stats() if self.settings.sum_stats else None
        if stats is None:
            return None
        count, mean, low, high = stats
        return sum_stats_line(count, *(format_number(number, self.settings) for number in (mean, low, high)))

    def _reset(self, _argument: str) -> None:
        self.engine.reset()
        self.last_copy = self.last_output = None  # (nor is the old result carried to convert mode)
        print('All variables and previous results have been cleared')

    # --- the prompt (#56-#58) ----------------------------------------------------------------

    def defines(self, word: str) -> bool:
        return word in self.engine.variables()

    def status_items(self) -> list[str]:
        settings = self.settings
        items = [f'prec {settings.precision}']
        if settings.places is not None:
            items.append(f'places {show_places(settings)}')
        if settings.display_format != 'default' or settings.pad:
            items.append(f'format {settings.display_format}' + (f' {settings.pad}' if settings.pad else ''))
        if settings.width is not None:
            items.append(f'width {settings.width}')
        if settings.commas:
            items.append('commas')
        if not settings.decimal:
            items.append('decimal off')
        if settings.suffixes == 'financial':
            items.append('financial suffixes')
        if self.engine.sum_mode:
            items.append(f'sum {format_number(self.engine.sum_total, settings)}')
        return items

    def split_request(self, text: str) -> tuple[str, Request | None]:
        """A display request at the end of the line, before any comment ("1 + 2 # in hex" has none). "in dec" is
        Python's "in" when dec is one of your variables ("1 in dec"); "as" always asks for a display."""
        start = comment_start(text)
        code = text if start is None else text[:start].rstrip()
        found = find_request(code)
        if found is None:
            return text, None
        rest, request, word, kind = found
        if word == 'in' and kind in self.engine.variables():
            return text, None
        return rest, request

    def preview(self, text: str, request: Request | None = None) -> str | None:
        if text.strip():
            value = self.engine.preview(text)
        elif request is None:
            value = None
        else:  # "as hex" on its own: the last result, or in sum mode the total
            value = self.engine.sum_total if self.engine.sum_mode else self.engine.ans
        if value is None or value is NOT_PREVIEWED:
            return None
        try:
            return '= ' + show_value(value, self.settings, request).display
        except Exception:  # noqa: BLE001 - e.g. "as hex" on a fraction: no preview
            return None

    def highlight(self, text: str) -> Fragments:
        return highlight_calc(text, self.engine, self.settings, self.command_words)

    # --- undo (#22) and the sum's entries (#23) ---------------------------------------------

    def snapshot(self) -> object:
        return self.engine.snapshot()

    def restore(self, state: object) -> None:
        assert isinstance(state, State)
        self.engine.restore(state)

    def same_state(self, a: object, b: object) -> bool:
        return isinstance(a, State) and isinstance(b, State) and a.same_as(b)

    def _list(self, _argument: str) -> None:
        def shown(number: Decimal) -> str:
            return format_number(number, self.settings)

        entries = [(shown(amount), shown(total)) for amount, total in self.engine.sum_entries]
        print(sum_list(entries, sum_mode=self.engine.sum_mode))
        stats = self._stats_line()
        if stats is not None:
            print(stats)

    # --- variables (#21) ---------------------------------------------------------------------

    def _vars(self, argument: str) -> None:
        if argument.strip().lower() == 'clear':
            count = len(self.engine.variables())
            self.engine.delete(list(self.engine.variables()))
            print(f'Removed {count} {plural(count, "variable")} (ans and prev are kept)')
            return
        if argument:
            raise CalcError(f'Expected "vars" or "vars clear", not "vars {argument}"')
        lines = self.variable_lines()
        print('\n'.join(lines) if lines else 'There are no variables yet')

    def variable_lines(self) -> list[str]:
        """Each variable as "name = value", then each import as its import line."""
        values, imports = [], []
        for name, value in self.engine.variables().items():
            if (line := self.engine.import_of(name)) is not None:
                imports.append(style.dim(line))
            elif (source := self.engine.definition(name)) is not None:
                values.append(f'{style.name(name)} = {source}')
            else:
                values.append(f'{style.name(name)} = {style.value(self._shown(value))}')
        return values + imports

    def _shown(self, value: object) -> str:
        try:
            return show_value(value, self.settings).display
        except Exception:  # noqa: BLE001 - a user's object whose repr fails
            return object.__repr__(value)

    def _del(self, argument: str) -> None:
        names = argument.replace(',', ' ').split()
        if not names:
            raise CalcError('Name the variables to remove, e.g. "del x y"')
        self.engine.delete(names)
        print(f'Removed {_and_list(names)}')

    def _encoded_variables(self) -> tuple[dict[str, Encoded], list[str]]:
        """Every variable as it's saved, and the names of those that can't be."""
        saved: dict[str, Encoded] = {}
        skipped: list[str] = []
        for variable, value in self.engine.variables().items():
            if (line := self.engine.import_of(variable)) is not None:
                saved[variable] = {'type': 'import', 'line': line}
            elif (source := self.engine.definition(variable)) is not None:
                # with the settings that decide what its literals mean, so "1m" means the same when it's loaded
                saved[variable] = {
                    'type': 'lambda',
                    'source': source,
                    **(self.engine.definition_settings(variable) or {}),
                }
            else:
                try:
                    saved[variable] = encode(value)
                except Unsaveable:
                    skipped.append(variable)
        return saved, skipped

    def _save(self, argument: str) -> None:
        name = _set_name(argument, 'save')
        saved, skipped = self._encoded_variables()
        if not saved:
            raise CalcError(
                'There are no variables that can be saved' if skipped else 'There are no variables to save'
            )

        def write() -> None:
            self.saves.write(name, saved, dt.datetime.now())
            count = len(saved)
            print(f'Saved {count} {plural(count, "variable")} as "{name}" ({self.saves.path(name)})')
            if skipped:
                print(
                    style.dim(
                        f'(not saved: {", ".join(skipped)}. Only numbers, text, True/False/None, lists, tuples, sets'
                        ' and dictionaries of them, lambdas and imports can be saved)'
                    )
                )

        existing = self.saves.find(name)
        if existing is None:
            write()
            return
        print(f'Replace {_described_set(existing)}? Enter "y" to confirm')
        print(style.dim('(anything else cancels)'))
        self.pending_confirmation = write

    def _load(self, argument: str) -> None:
        name = _set_name(argument, 'load')
        saved = self.saves.read(name)
        before = self.engine.variables()
        loaded, problems = self._load_variables(saved)
        count = len(loaded)
        print(
            f'Loaded {count} {plural(count, "variable")} from "{name}"' + (f': {", ".join(loaded)}' if loaded else '')
        )
        replaced = [variable for variable in loaded if variable in before]
        if replaced:
            print(style.dim(f'(replaced the current {", ".join(replaced)})'))
        for problem in problems:
            print(style.problem(problem))

    def _load_variables(self, saved: dict[str, Any]) -> tuple[list[str], list[str]]:
        """Load a saved set's variables; the names loaded, and a message for each that couldn't be."""
        loaded, problems = [], []
        # imports first, so values and lambdas that use them work
        order = sorted(saved.items(), key=lambda item: _LOAD_ORDER.get(_kind_or_none(item[1]), 1))
        for variable, data in order:
            try:
                kind = _kind(data)
                if kind == 'import':
                    line = data.get('line')
                    if not isinstance(line, str) or not is_import(line):
                        raise ValueError('a damaged import')
                    self.engine.run_import(line)
                elif kind == 'lambda':
                    source = data.get('source')
                    if not isinstance(source, str):
                        raise ValueError('a damaged lambda')
                    typed_under = {key: data[key] for key in ('suffixes', 'commas', 'decimal') if key in data}
                    self.engine.define(variable, source, typed_under or None)
                else:
                    self.engine.set_variable(variable, decode(data))
            except Exception as error:  # noqa: BLE001 - one bad entry shouldn't stop the rest loading
                message = (
                    str(error) if isinstance(error, (CalcError, ValueError)) else f'{type(error).__name__}: {error}'
                )
                problems.append(f'Could not load {variable}: {message}')
                continue
            loaded.append(variable)
        return loaded, problems

    # --- autosave ----------------------------------------------------------------------------

    def session_started(self) -> list[str]:
        """With autosave on, load the variables saved when calc last closed."""
        if not self.settings.autosave or not self.autosaves.exists(AUTOSAVE_NAME):
            return []
        try:
            saved = self.autosaves.read(AUTOSAVE_NAME)
        except CalcError as error:
            return [style.problem(f'(autosave: {error})')]
        loaded, problems = self._load_variables(saved)
        lines = [style.problem(f'(autosave: {problem})') for problem in problems]
        if loaded:
            count = len(loaded)
            names = ', '.join(loaded)
            lines.insert(0, f'Loaded {count} {plural(count, "variable")} from last time (autosave is on): {names}')
        return lines

    def state_changed(self) -> None:
        """With autosave on, save the variables as they are now (quietly; a failure is reported once)."""
        if not self.settings.autosave:
            return
        saved, _ = self._encoded_variables()
        try:
            if saved:
                self.autosaves.write(AUTOSAVE_NAME, saved, dt.datetime.now())
            elif self.autosaves.exists(AUTOSAVE_NAME):
                self.autosaves.delete(AUTOSAVE_NAME)
        except CalcError as error:
            print(style.problem(f'(autosave: {error})'))

    def _saves(self, argument: str) -> None:
        words = argument.split(maxsplit=1)
        if words and words[0].lower() == 'delete':
            self._delete(words[1] if len(words) == 2 else '')
            return
        sets = self.saves.sets()
        if argument.strip().lower() == 'clear':
            if not sets:
                print('There are no saved variables to delete')
                return
            names = ', '.join(saved.name for saved in sets)
            count = len(sets)
            print(f'Delete all {count} saved {plural(count, "set")} of variables ({names})? Enter "y" to confirm')
            print(style.dim('(anything else cancels)'))

            def delete_all() -> None:
                for saved in sets:
                    self.saves.delete(saved.name)
                print(f'Deleted {count} saved {plural(count, "set")} of variables')

            self.pending_confirmation = delete_all
            return
        if argument:
            raise CalcError(f'Expected "saves" or "saves clear", not "saves {argument}"')
        if not sets:
            print(f'Nothing has been saved yet: enter {style.cmd("save NAME")} to save your variables')
            return
        rows = []
        for saved in sets:
            when = _when(saved.saved) if saved.saved else ''
            rows.append([style.name(saved.name), f'{saved.count} {plural(saved.count, "variable")}', style.dim(when)])
        print('\n'.join(style.table(rows)))

    def _delete(self, argument: str) -> None:
        name = _set_name(argument, 'delete')
        existing = self.saves.find(name)
        if existing is None:
            self.saves.delete(name)  # (reports that there's no such set)
            return

        def delete() -> None:
            self.saves.delete(name)
            print(f'Deleted the saved variables "{name}"')

        print(f'Delete {_described_set(existing)}? Enter "y" to confirm')
        print(style.dim("(anything else cancels; this can't be undone)"))
        self.pending_confirmation = delete

    # ----------------------------------------------------------------------------------------
    # Evaluation
    # ----------------------------------------------------------------------------------------

    def evaluate(self, text: str, request: Request | None = None) -> Output | None:
        self.engine.command_words = self.command_words
        outcome = self.engine.evaluate(text)
        if outcome is None:
            return None
        if isinstance(outcome, list):
            return Output('\n'.join(self._describe_import(item) for item in outcome))
        output = self._describe_value(outcome, request)
        if output is not None and _DATE_PAT.search(text):
            # "5/16/26 - 1/20/26" is valid Python, so it's worked out as division; say where dates work
            note = style.dim('(if those are dates, enter "time" to switch to time mode, where they work as dates)')
            output = replace(output, text=f'{output.text}\n{note}')
        if output is not None and not self._explained_double_factorial and has_double_factorial(text, self.settings):
            self._explained_double_factorial = True
            note = style.dim(
                '("n!!" is (n!)!, the factorial of n!, not the double factorial n × (n-2) × ...; this is said once)'
            )
            output = replace(output, text=f'{output.text}\n{note}')
        return output

    def redisplay(self, request: Request) -> Output | None:
        if self.engine.sum_mode:  # the running total, which is what "copy" copies in sum mode
            total = self.engine.sum_total
            shown = show_value(total, self.settings, request)
            text = total_line(shown.display) + (f'\n{style.dim(f"({shown.note})")}' if shown.note else '')
            return Output(text, shown.text, value=total, raw=self._raw(total))
        if self.engine.ans is None:
            raise CalcError(f'There is no result to show {request}')
        return self._result(self.engine.ans, show_value(self.engine.ans, self.settings, request))

    def _result(self, value: object, shown: Shown, text: str | None = None) -> Output:
        """An Output for `value`, shown as `shown`: with any note under it, and its raw value for "copy raw"."""
        text = style.value(shown.display) if text is None else text
        if shown.note:
            text += '\n' + style.dim(f'({shown.note})')
        plain = value if isinstance(value, (Decimal, int, float)) and not isinstance(value, bool) else None
        if (what := _not_data(value)) is not None:  # its text is an address or a name, not worth pasting
            return Output(text, value=plain, uncopyable=f'the last result is {what}')
        return Output(text, shown.text, value=plain, raw=self._raw(value))

    def _raw(self, value: object) -> str | None:
        """For "copy raw": a number at full precision, or a list (tuple, ...) of numbers with each one so;
        None (the same as "copy") for anything else."""
        if isinstance(value, (Decimal, int, float)) and not isinstance(value, bool):
            return raw_text(value, self.settings.precision)
        if isinstance(value, (list, tuple, set, frozenset, dict)):
            plain = replace(self.settings, places=None, commas=False, display_format='default', pad=0)
            try:
                return format_value(value, plain)
            except Exception:  # noqa: BLE001 - a user's object whose repr fails: just copy what's shown
                return None
        return None

    def error_hint(self, text: str, error: Exception) -> str | None:
        """For "9:30am + 5 hours" and the like: time mode is where those work."""
        if isinstance(error, (SyntaxError, ValueError)) and _TIME_PAT.search(text):
            return '(for times and dates, enter "time" to switch to time mode)'
        return None

    def _describe_value(self, outcome: Value, request: Request | None) -> Output | None:
        shown = show_value(outcome.value, self.settings, request)
        approximate = outcome.float_math is not None or (outcome.fallback is not None and _is_number(outcome.value))
        if approximate and _is_number(outcome.value) and not shown.approximate:
            shown = replace(shown, approximate=True)  # "≈": only about 16 of its digits mean anything
        if outcome.target is not None:
            source = self.engine.definition(outcome.target)  # a lambda: shown as typed
            described = style.value(shown.display) if source is None else source
            output = self._result(outcome.value, shown, f'Set {style.name(outcome.target)} to {described}')
        elif outcome.value is None:
            return None
        elif outcome.summed is not None:
            # in sum mode the clipboard gets the running total, ready to paste once the last number is in
            amount = outcome.summed
            magnitude = show_value(abs(amount), self.settings, request).display
            total = self.engine.sum_total
            total_shown = show_value(total, self.settings, request)
            text = sum_added(style.value(magnitude), negative=amount < 0, total=total_shown.display)
            stats = self._stats_line()
            if stats is not None:
                text = f'{text}\n{stats}'
            output = Output(text, total_shown.text, value=total, raw=self._raw(total))
        elif self.engine.sum_mode:
            what = 'a number' if _is_number(outcome.value) or isinstance(outcome.value, complex) else 'a real number'
            reason = 'a complex number' if isinstance(outcome.value, complex) else f'not {what}'
            text = f'{style.value(shown.display)}\n{style.dim(f"({reason}, so not added to the sum)")}'
            output = self._result(outcome.value, shown, text)
        else:
            output = self._result(outcome.value, shown)
        return replace(output, text='\n'.join([output.text, *self._notes(outcome)]))

    def _notes(self, outcome: Value) -> list[str]:
        """The dim lines under a result: floats used, digits rounded away, a command word assigned, "3!!"."""
        notes = []
        if outcome.fallback is not None:
            notes.append(self._fallback_note(outcome))
        elif outcome.float_math is not None:
            notes.append(
                f'({outcome.float_math}() works in floats, so this is accurate to about 16 significant digits)'
            )
        if outcome.rounded_whole:
            notes.append(
                f'(a whole number with more digits than the precision ({self.settings.precision:,}), so its last'
                ' digits were rounded away: raise "prec" to keep them, or use "decimal off" for exact whole numbers)'
            )
        if outcome.target is not None and outcome.target in self.command_words:
            notes.append(
                f'("{outcome.target}" is also a command, which is what it runs on its own: use the variable in an'
                f' expression, such as "{outcome.target} + 0", or see it with "vars")'
            )
        return [style.dim(note) for note in notes]

    def _fallback_note(self, outcome: Value) -> str:
        detail = f' ({outcome.fallback})' if self.settings.debug else ''
        precision = ': about 16 significant digits' if isinstance(outcome.value, (float, complex)) else ''
        return f"(Decimal arithmetic couldn't do part of this{detail}, so floats were used there{precision})"

    def _describe_import(self, item: Imported) -> str:
        decimal_math = self.settings.decimal and 'math' in (item.target, item.source)
        note = f' {style.dim("(the Decimal-aware version)")}' if decimal_math else ''
        if item.source is None:
            if item.alias:
                return f'Imported {style.module(item.target)} as {style.name(item.name)}{note}'
            return f'Imported {style.name(item.target)}{note}'
        if item.alias:
            return f'Imported {item.target} from {style.module(item.source)} as {style.name(item.name)}{note}'
        return f'Imported {style.name(item.name)} from {style.module(item.source)}{note}'

    # ----------------------------------------------------------------------------------------
    # Completion
    # ----------------------------------------------------------------------------------------

    def suggestions(self, text: str, explicit: bool) -> list[Suggestion]:
        """Tab completes variable, function and module names, and attributes after a "."."""
        if not explicit:
            return []  # never pop up while an expression is being typed
        word = current_word(text)
        if word[:1].isdigit():
            return []
        namespace = self.engine.namespace
        if '.' in word:
            base, _, partial = word.rpartition('.')
            obj = _resolve(base, namespace)
            if obj is None:
                return []
            names = sorted({name for name in _attribute_names(obj) if not name.startswith('_')})
            return matching(partial, ((name, _describe(inspect.getattr_static(obj, name, None))) for name in names))
        names = self.engine.user_names()
        return matching(word, ((name, _describe(namespace.get(name))) for name in names))

    # ----------------------------------------------------------------------------------------
    # Help
    # ----------------------------------------------------------------------------------------

    def known_names(self) -> list[str]:
        return self.engine.user_names()

    def help_lines(self) -> list[str]:
        lines = self.help_intro()
        for _, section in self.help_sections().values():
            lines += ['', *section]
        return lines

    def help_intro(self) -> list[str]:
        c, v, d = style.cmd, style.value, style.dim
        return [
            style.heading('Calc mode'),
            f'Enter a Python expression. Every number you type becomes an exact Decimal, so {c("0.1 + 0.2")} is',
            f'exactly {v("0.3")}. Arithmetic is rounded to the precision setting ({c("prec")}), currently'
            f' {v(f"{self.settings.precision:,}")} significant digits.',
            f"Results follow Python's rules ({c('-7 // 2')} is {v(-4)}),"
            ' and whole Decimals work wherever Python needs an',
            "int. If Decimal arithmetic can't do part of a line (say, multiplying by a float from an imported",
            'module), floats are used for just that part, and a note says so.',
            d('The prompt is Python itself, so anything you paste runs as code: only paste what you trust.'),
        ]

    def help_sections(self) -> dict[str, tuple[str, list[str]]]:
        h, c, n, v, d = style.heading, style.cmd, style.name, style.value, style.dim
        math_lines = [
            h('Math'),
            f"Everything in Python's math module can be used directly or as {c('math.<name>')}. Trig uses radians.",
            f'    Full Decimal precision: {", ".join(mathlib.FULL_PRECISION_FUNCTIONS[:9])},',
            f'    {", ".join(mathlib.FULL_PRECISION_FUNCTIONS[9:])},',
            f'    and the constants {style.choices(mathlib.PRECISE_CONSTANTS, "and", quote=False)}.'
            f' (pi is rounded too, so {c("sin(pi)")} is given as {v(0)}.)',
            f'    Everything else ({n("gamma")}, {n("erf")}, ...) computes with floats, about 16 significant digits:',
            f'    the result is marked "≈", with a note. The builtin {n("pow")} is exact; {n("math.pow")} uses'
            ' floats.',
            f"    {n('round')}, {n('divmod')}, // and % give Python's answers exactly. bin, hex, oct, chr, range,"
            ' format',
            '    and list indexes accept whole Decimals, and so do the bitwise operators & | ^ << >> and ~.',
            f"    Integer results are limited to {MAX_INT_DIGITS:,} digits, so a mistyped factorial can't hang.",
            f'{c("5!")} is factorial(5). It binds tighter than anything else: {c("2**3!")} is 2 to the 6th,'
            f' {c("-3!")} is -6 and {c("3!!")} is (3!)! = 720',
            '(not the double factorial). "!" straight after a number, a name or a bracket is a factorial, except'
            f' before "=": {c("5!=3")} is still "not equal".',
            *_examples(MATH_EXAMPLES),
        ]
        bits = [
            h('Bits and bytes'),
            'For registers and bit fields. They take and give whole numbers;'
            f' show a result with {c("as hex")} or {c("as bin")}.',
            *style.table([[c(call), d(f'-> {result}'), does] for call, result, does in BIT_HELPERS]),
            f'With {c("width 32")} (or 8, 16, 64), negative numbers in hex and binary show as the bit pattern'
            ' a register of',
            f'that width holds: {c("-10 as hex")} gives {v("0xFFFFFFF6")}.',
            f'Arithmetic is rounded to {c("prec")} significant digits, even on whole numbers: at the default 28,'
            f' {c("(1 << 100) - 1")}',
            f'loses its low bits (it has 31 digits), and a note says so. Use {c("prec 40")} (or more) for wide'
            f' registers, or {c("decimal off")}.',
        ]
        numbers = [
            h('Numbers'),
            *_examples(LITERAL_EXAMPLES),
            f'Text in quotes is never rewritten, so {c(EXACT_LITERAL)} keeps every',
            'digit. Numbers you type are also kept in full, even beyond the precision. Numbers in the braces of',
            f'an f-string are Decimals too: {c(FSTRING_EXAMPLE)} gives {v("0.3")}.',
            f"Outside brackets a comma is refused, so {c('1,000')} can't quietly become a tuple: write tuples as",
            f'{c("(1, 2)")}. (The parameters of a lambda are separated by commas as usual.)',
            f'{c("2j")} is an imaginary number, as in Python; complex numbers are worked out with floats.',
        ]
        suffixes = [
            h('Suffixes'),
            f'A suffix scales a number. The suffix set is currently {v(self.settings.suffixes)}; change it with',
            f'{c("suffix metric")} or {c("suffix financial")}.',
            *_suffix_table(self.settings.suffixes),
            *_examples(SUFFIX_EXAMPLES),
        ]
        percent = [
            h('Percent and modulo'),
            '"%" right after a number is a percentage when no operand follows it (a + or - sign doesn\'t count);',
            'otherwise it is modulo.',
            *_examples(PERCENT_EXAMPLES),
        ]
        variables = [
            h('Previous results and variables'),
            f'{n("ans")} or {n("_")} is the last result; {n("prev")} or {n("__")} is the one before it.',
            f'    {c("1 + 2 + 3")} gives {v(6)}: now {n("ans")} is {v(6)}.',
            f'    {c("3 / 2")} gives {v(1.5)}: now {n("ans")} is {v(1.5)} and {n("prev")} is {v(6)}.',
            f'Assign with {c("x = 2")}, and update with {c("x += 1")}, {c("x *= 3")}'
            ' and so on (any of + - * / // % ** & | ^',
            f'<< >>). Without a name, they update the last result. Names can use any letters ({c("π = 3")} works).',
            f'{style.choices(sorted(RESERVED_NAMES), "and")} have special meanings here, and ans, _, prev and __ are'
            ' kept up to date by the',
            'calculator, so none of them can be variable names. A command word can be one'
            f' ({c("width = 5")}), but on its own',
            f'it still runs the command: use it in an expression ({c("width + 0")}). {c("reset")} forgets every'
            ' variable.',
            *_examples(VARIABLE_EXAMPLES),
        ]
        saves = [
            h('Your variables'),
            f'{c("vars")} lists your variables, {c("del")} removes the ones named ({c("del x y")}), and'
            f' {c("vars clear")} removes all of',
            'them (ans and prev stay).',
            f'{c("save")} saves them under a name ({c("save work")}), and {c("load")} adds them back'
            f' ({c("load work")}), now or in a later',
            f'session, replacing any with the same name. {c("saves")} lists the saved sets, {c("delete")}'
            f' deletes one ({c("delete work")})',
            f'and {c("saves clear")} deletes them all; each asks first, and so does saving over a set.',
            'Numbers, text, True/False/None, and lists, tuples, sets and dictionaries of them are saved, and lambdas',
            'and imports by their text (a lambda with the suffix, comma and decimal settings it was typed under).',
            f'Nothing is saved or loaded unless you ask, or turn on {c("autosave on")}: then your variables are'
            ' saved as',
            'they change, and loaded again the next time calc starts.',
        ]
        imports = [
            h('Imports and comments'),
            f'{c("import statistics")}, {c("import base64 as b64")}'
            f' and {c("from fractions import Fraction")} work as in',
            f'Python; {c("import math")} gives the Decimal-aware math. Anything after a {c("#")} is a comment.',
        ]
        sum_lines = [
            h('Sum mode'),
            f'Enter {c("sum")} to start a running total:'
            f' every result is added to it until you enter {c("sum")} again,',
            'and the clipboard gets the running total rather than the number just entered. Enter amounts on their',
            f'own: {c("+= 5")} is refused, since it would add {n("ans")} + 5.'
            f' In an expression, {n("sum")} is the running total',
            f"(the last one, once sum mode is off), and {c('sum([1, 2])')} is still Python's sum()."
            f' {c("list")} shows the entries with the',
            f'total after each, and {c("undo")} takes back the last one. Pasting a column of numbers adds each one;'
            f' {c("as hex")}',
            'on its own shows the total that way.',
            f'{c("sum stats on")} also shows the count, mean, min and max of the entries after each one, in'
            f' {c("list")}, and at the end;',
            f"{c('sum stats off')} stops it, and {c('sum stats')} says which it is (it's a setting, kept between"
            ' sessions, and works in time mode too).',
            *style.table(
                [
                    [c('sum'), d('sum mode is now enabled; total: 0')],
                    [c('5 - 3'), d('added 2 to the total; total: 2')],
                    [c('-4'), d('subtracted 4 from the total; total: -2')],
                    [c('sum'), d('sum mode is now disabled; final total: -2')],
                ]
            ),
        ]
        commas = [
            h('Comma grouping'),
            f'After {c("commas on")}, commas group digits in what you type and in results. Inside function calls and',
            'subscripts commas still separate arguments, and outside brackets a comma must start a group of exactly',
            '3 digits.',
            *_examples(COMMA_EXAMPLES),
        ]
        display = [
            h('Display'),
            f'{c("format bin")} and {c("format hex")} show whole-number results in binary or hex,'
            f' and {c("format eng")} with',
            f'SI prefixes (4.7k, 220n; micro is "u"). {c("format default")} goes back.'
            ' Add a number to zero-pad to that',
            f'many digits. With {c("commas on")}, binary and hex digits are grouped in fours with "_".'
            f' {c("decimal off")}',
            'uses plain floats for everything.',
            *_examples(FORMAT_EXAMPLES),
        ]
        commands = [
            h('Calc mode commands'),
            *style.table([[c(command.signature), command.summary] for command in self.commands()]),
        ]
        return {
            'math': ('math functions, which are at full precision, and factorials', math_lines),
            'bits': ('bit and byte helpers, and registers', bits),
            'numbers': ('how numbers can be typed', numbers),
            'suffixes': ('5k, 2.2u, 1m: scaling suffixes', suffixes),
            'percent': ('"%" as a percentage or modulo', percent),
            'variables': ('ans, prev and your own variables', variables),
            'saves': ('listing, saving and loading variables', saves),
            'imports': ('imports and comments', imports),
            'sum': ('sum mode: a running total', sum_lines),
            'commas': ('commas grouping digits', commas),
            'display': ('binary, hex and engineering display', display),
            'commands': ("calc mode's commands", commands),
        }


def _examples(examples: Sequence[Example]) -> list[str]:
    rows = []
    for example in examples:
        row = [style.cmd(example.source), f'-> {style.value(example.result)}']
        if example.note:
            row.append(style.dim(example.note))
        rows.append(row)
    return style.table(rows)


def _suffix_table(current: SuffixMode) -> list[str]:
    rows: list[list[str]] = []
    for mode, table in SUFFIX_TABLES.items():
        by_power: dict[int, list[str]] = {}
        for letter, power in table.items():
            if letter.isascii() or letter == 'µ':  # Greek mu is accepted too, but not worth listing
                by_power.setdefault(power, []).append(letter)

        label = f'{mode} (current)' if mode == current else mode
        financial = mode == 'financial'
        rows.append([label, _suffix_cells(by_power, sorted(p for p in by_power if p > 0), financial)])
        if any(p < 0 for p in by_power):
            rows.append(['', _suffix_cells(by_power, sorted((p for p in by_power if p < 0), reverse=True), financial)])
    rows.append(['either', f'{style.name("%")} 1/100'])
    return style.table(rows)


def _suffix_cells(by_power: dict[int, list[str]], powers: list[int], financial: bool) -> str:
    return '  '.join(f'{style.name("/".join(by_power[p]))} {f"{10**p:,}" if financial else f"10^{p}"}' for p in powers)


def _resolve(dotted: str, namespace: dict[str, Any]) -> Any:
    """The object a dotted name refers to ("math", "os.path"), or None. Nothing is called or evaluated."""
    parts = dotted.split('.')
    if not all(part.isidentifier() for part in parts) or parts[0] not in namespace:
        return None
    obj = namespace[parts[0]]
    for part in parts[1:]:
        try:
            obj = inspect.getattr_static(obj, part)  # never runs a property or __getattr__
        except AttributeError:
            return None
    return obj


_DESCRIPTION_LENGTH: Final = 24


def _attribute_names(obj: Any) -> list[str]:
    """The attribute names of `obj`, without running a __dir__ it defines itself (as dir() would)."""
    try:
        return list(type.__dir__(obj) if isinstance(obj, type) else object.__dir__(obj))
    except Exception:  # noqa: BLE001 - completion must never fail
        return []


def _describe(obj: Any) -> str:  # noqa: PLR0911 - one return for each kind of value
    """A few words about a name, for the completion menu.

    Pressing Tab describes every variable, so this does a small, fixed amount of work: a big list is
    "list[3000000]", not the start of its repr.
    """
    if isinstance(obj, RunningTotal):
        return f'running total {_shorten(str(obj))}, or sum()'
    if isinstance(obj, types.ModuleType | types.SimpleNamespace):
        return 'module'
    if isinstance(obj, type):
        return 'class'
    if callable(obj):
        return 'function'
    if obj is None:
        return ''
    if isinstance(obj, bool | float | Decimal):
        return _shorten(str(obj))  # (a Decimal's text is as long as its digits: at most the precision, or as typed)
    if isinstance(obj, int):
        if obj.bit_length() <= 64:
            return _shorten(str(obj))
        return f'int, about {round(obj.bit_length() * math.log10(2)):,} digits'
    if isinstance(obj, str | bytes):
        return _shorten(repr(obj[: _DESCRIPTION_LENGTH + 2]))
    if isinstance(obj, list | tuple | set | frozenset | dict):
        return f'{type(obj).__name__}[{len(obj)}]'
    return type(obj).__name__


def _shorten(text: str) -> str:
    return text if len(text) <= _DESCRIPTION_LENGTH else text[: _DESCRIPTION_LENGTH - 3] + '...'


def _and_list(names: Sequence[str]) -> str:
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]


def _set_name(argument: str, command: str) -> str:
    name = argument.strip()
    if not name:
        raise CalcError(f'Give a name, e.g. "{command} work"')
    return name


def _described_set(saved: SavedSet) -> str:
    """'the 3 variables saved as "work" on 5/16/2026 9:30am'"""
    when = f' on {_when(saved.saved)}' if saved.saved else ''
    return f'the {saved.count} {plural(saved.count, "variable")} saved as "{saved.name}"{when}'


def _is_number(value: object) -> bool:
    return isinstance(value, (Decimal, int, float)) and not isinstance(value, bool)


def _when(moment: dt.datetime) -> str:
    """5/16/2026 9:30am"""
    hour = moment.hour % 12 or 12
    return f'{moment.month}/{moment.day}/{moment.year} {hour}:{moment.minute:02}{"am" if moment.hour < 12 else "pm"}'


_LOAD_ORDER: Final[dict[str | None, int]] = {'import': 0, 'lambda': 2}  # everything else: 1


def _kind_or_none(data: object) -> str | None:
    kind = data.get('type') if isinstance(data, dict) else None
    return kind if isinstance(kind, str) else None


def _kind(data: object) -> str:
    kind = _kind_or_none(data)
    if kind is None:
        raise ValueError('a damaged entry')
    return kind


def _not_data(value: object) -> str | None:
    """What `value` is ("a function"), when it's code rather than data: nothing to paste anywhere."""
    if isinstance(value, (Decimal, int, float, str, bytes, list, tuple, set, frozenset, dict, complex)):
        return None
    if isinstance(value, (types.ModuleType, mathlib.MathModule)):
        return 'a module'
    if isinstance(value, type):
        return 'a class'
    if callable(value):
        return 'a function'
    return None
