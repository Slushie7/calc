"""Evaluates calc-mode input.

Every numeric literal is converted to a Decimal before Python sees the expression, and the
expression runs in a namespace of its own, holding the Decimal-aware math functions, the user's
variables and the previous results. (This keeps assignments apart from the calculator's own
state; it isn't a sandbox. The prompt is a full Python interpreter, so "import calc.settings" or
__import__('os') reach anything.)

How a line is handled:

    1. "import ..." and "from ... import ..." are run as imports (imports.py).
    2. "x = <expr>", "x += <expr>" and "+= <expr>" (applied to the last result) are split off.
    3. The expression is rewritten (rewrite.py): numbers become exact constructor calls
       ("5k" -> "__dec__('5E+3')"), including inside f-strings, "mod" between two operands
       becomes "%", and "5!" a factorial.
    4. Unclosed brackets are closed, and the expression is compiled (compiler.py), with its
       arithmetic, bitwise operators, subscripts and calls routed through the helpers in
       operators.py, which give Python's answers with Decimals (floor division, list indexes, ...)
       and fall back to floats for the single operation or call that Decimal can't do.
    5. It's evaluated with the precision setting.

The live preview of a line, worked out without running anything that could change something, is
in preview.py.
"""

import builtins
import copy
import keyword
import math
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal, Inexact, localcontext
from fractions import Fraction
from types import CodeType, FunctionType
from typing import Any, Final

from ...display import to_decimal
from ...errors import CalcError
from ...settings import Settings
from . import mathlib, preview
from .bits import DECIMAL_BITS, INT_BITS
from .compiler import (
    ARITHMETIC_NAME,
    BITWISE_NAME,
    CALL_NAME,
    DECIMAL_NAME,
    FACTORIAL_NAME,
    FLOAT_NAME,
    INDEX_NAME,
    INTERNAL_NAMES,
    INVERT_NAME,
    Compiled,
    close_brackets,
    compile_expression,
    recursion_room,
)
from .imports import Imported, is_import, run_import
from .numfmt import clean_decimal
from .operators import Operators, RunningTotal
from .rewrite import reject_leading_operator, rewrite
from .tokenizer import ASSIGN_PAT, AUG_ASSIGN_PAT

# Words with a special meaning in this calculator, so they can't also be variable names
RESERVED_NAMES: Final = frozenset({'sum', 'mod', 'fraction'})  # ("x in fraction" is a display request)

# Names the calculator keeps up to date itself, which aren't the user's variables
RESULT_NAMES: Final = frozenset({'ans', '_', 'prev', '__', 'sum'})

# What each of them is, for the error when one is assigned to ("prev = 3" was overwritten straight away)
_RESULT_MEANINGS: Final = {
    'ans': 'the last result',
    '_': 'the last result',
    'prev': 'the result before the last one',
    '__': 'the result before the last one',
}

# Undo restores the contents of lists, dictionaries, sets and bytearrays of plain values ("L.append(3)" can be
# undone) when they hold at most this many items, counting nested ones; bigger ones aren't copied every line.
UNDO_CONTENTS_LIMIT: Final = 1000
_PLAIN_TYPES: Final = (type(None), bool, int, float, complex, Decimal, Fraction, str, bytes)
_MUTABLE_CONTAINERS: Final = (list, dict, set, bytearray)


@dataclass(frozen=True)
class Definition:
    """A lambda typed at the prompt: its source, the function, and the settings it was typed under, which decide
    what its literals mean ("1m" is a thousandth with metric suffixes, a million with financial ones)."""

    source: str
    value: Any
    suffixes: str
    commas: bool
    decimal: bool

    def typed_under(self) -> dict[str, Any]:
        return {'suffixes': self.suffixes, 'commas': self.commas, 'decimal': self.decimal}


@dataclass(frozen=True, eq=False)
class State:
    """A snapshot of the evaluator, for undo. Two are the same when they hold the very same objects."""

    namespace: dict[str, Any]
    ans: Any
    prev: Any
    sum_mode: bool
    sum_total: Decimal
    sum_entries: list[tuple[Decimal, Decimal]]  # never changed in place, so sharing it is safe
    definitions: dict[str, Definition]
    imports: dict[str, tuple[str, Any]]
    installed: dict[str, Any]
    installed_decimal: bool | None
    # copies of the small lists, dictionaries and sets in the namespace, by name, so that a change made in
    # place ("L.append(3)") is a step undo can take back (see UNDO_CONTENTS_LIMIT)
    contents: dict[str, Any] = field(default_factory=dict)

    def same_as(self, other: State) -> bool:
        """Identity, not equality: "x = 5" when x is already 5 still made a new object, and is a step
        that can be undone; while comparing values could run a user's own __eq__. (The copies of containers
        are compared by value: they only hold plain values, whose == is Python's own.)"""
        if self.namespace.keys() != other.namespace.keys():
            return False
        if any(value is not other.namespace[name] for name, value in self.namespace.items()):
            return False
        return (
            self.ans is other.ans
            and self.prev is other.prev
            and self.sum_mode == other.sum_mode
            and self.sum_total is other.sum_total
            and self.sum_entries is other.sum_entries
            and self.contents.keys() == other.contents.keys()
            and all(_same_contents(self.contents[name], other.contents[name]) for name in self.contents)
        )


@dataclass(frozen=True)
class Value:
    """The result of evaluating an expression."""

    value: Any
    target: str | None = None  # the variable assigned, when the line was an assignment
    summed: Decimal | None = None  # the amount added to the running total, in sum mode
    fallback: str | None = None  # why Decimal arithmetic failed, when floats were used for part of it
    float_math: str | None = None  # a math function that could only work in floats ("gamma"), if one was used
    rounded_whole: bool = False  # a whole number with more digits than the precision, so rounded (2**100)


type Outcome = Value | list[Imported]


class Evaluator:
    """Evaluates calc-mode lines and keeps their state: variables, previous results, the running sum."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.sum_mode = False
        self.sum_total = Decimal(0)
        self.sum_entries: list[tuple[Decimal, Decimal]] = []  # (amount, total after it), for "list"
        self.command_words: frozenset[str] = frozenset()  # words that run a command, so can't be variables
        self.ops = Operators()
        self._libraries = {True: mathlib.decimal_library(), False: mathlib.float_library()}
        for decimal, library in self._libraries.items():
            library.extras.update(divmod=self.ops.divmod, pow=self.ops.power)
            library.extras.update((DECIMAL_BITS if decimal else INT_BITS).entries())
        self._constant_digits: dict[str, int] = {}  # precision each full-precision constant was computed at
        self._used_constants: set[str] = set()  # constants any expression has used, kept at the current precision
        self.namespace: dict[str, Any] = {}
        self.ans: Any = None
        self.prev: Any = None
        self._installed: dict[str, Any] = {}  # library objects currently in the namespace
        self._installed_decimal: bool | None = None  # which library they came from
        # how variables were made, for "vars" and "save": name -> the lambda, or (the import line, the object)
        self._definitions: dict[str, Definition] = {}
        self._imports: dict[str, tuple[str, Any]] = {}
        # names bound to pi, tau or e by an import ("from math import pi as P"): name -> which constant
        self._constant_aliases: dict[str, str] = {}
        self.reset()

    # ----------------------------------------------------------------------------------------
    # State
    # ----------------------------------------------------------------------------------------

    @property
    def library(self) -> mathlib.Library:
        return self._libraries[self.settings.decimal]

    def reset(self) -> None:
        """Forget all variables and previous results."""
        # eval() adds __builtins__ to a namespace that lacks it; put it there from the start, so the
        # first line run after "undo" restored a snapshot doesn't look like a change (and an undo step)
        self.namespace = {'__builtins__': builtins.__dict__}
        self.ans = self.prev = None
        self._definitions = {}
        self._imports = {}
        self._installed = {}
        self._installed_decimal = None
        self._sync_library()
        self._publish_results()

    def toggle_sum(self) -> bool:
        """Turn sum mode on (starting a new total) or off. Returns the new state."""
        self.sum_mode = not self.sum_mode
        if self.sum_mode:
            self.sum_total = Decimal(0)
            self.sum_entries = []
            self._publish_results()
        return self.sum_mode

    def user_names(self) -> list[str]:
        """Names the user can type: variables, results, math functions, builtins (for completion)."""
        names = {name for name in self.namespace if not (name.startswith('__') and name.endswith('__'))}
        names |= {name for name in dir(builtins) if not name.startswith('_')}
        return sorted(names)

    def _publish_results(self) -> None:
        self.namespace['ans'] = self.namespace['_'] = self.ans
        self.namespace['prev'] = self.namespace['__'] = self.prev
        self.namespace['sum'] = RunningTotal(self.sum_total)
        self.namespace.update(
            {
                DECIMAL_NAME: Decimal,
                FLOAT_NAME: float,
                ARITHMETIC_NAME: self.ops.arithmetic,
                BITWISE_NAME: self.ops.bitwise,
                INVERT_NAME: self.ops.invert,
                INDEX_NAME: self.ops.index,
                CALL_NAME: self.ops.call,
                FACTORIAL_NAME: self._factorial,
            }
        )

    def _factorial(self, value: Any) -> Any:
        """n!, with the math library's size limit, so "100000!" is refused rather than hanging."""
        if isinstance(value, float) and value.is_integer():
            value = int(value)  # with decimal off, "5.0!" as for "5!"
        whole = isinstance(value, int) or (
            isinstance(value, Decimal) and value.is_finite() and value == value.to_integral_value()
        )
        if isinstance(value, bool) or not whole or value < 0:
            shown = str(value) if isinstance(value, Decimal) else repr(value)
            raise CalcError(f"Factorial (!) needs a whole number that isn't negative, not {shown}")
        return self.library.math_names['factorial'](value)

    def _sync_library(self) -> None:
        """Make the namespace's math match the decimal setting, leaving alone any name the user reassigned."""
        decimal = self.settings.decimal
        if self._installed_decimal == decimal:
            return
        entries = self.library.entries()
        for name, obj in entries.items():
            if name not in self.namespace or self.namespace[name] is self._installed.get(name):
                self.namespace[name] = obj
        self._installed = entries
        self._installed_decimal = decimal

    def _use_constants(self, compiled: Compiled) -> None:
        """Note which of pi, tau and e the expression reads (by those names, as math.pi, or under a name an
        import gave them), and bring every one used so far up to the current precision, so a function defined
        before "prec 50" gets 50-digit pi too."""
        used = set(compiled.names) & set(mathlib.PRECISE_CONSTANTS)
        module = self.library.module
        used |= {attr for name, attr in compiled.attributes if self.namespace.get(name) is module}
        used |= {constant for name, constant in self._constant_aliases.items() if name in compiled.names}
        self._used_constants |= used
        self._bring_constants_up_to_date()

    def _bring_constants_up_to_date(self) -> None:
        if not self.settings.decimal:
            return
        digits = self.settings.precision
        for constant in sorted(self._used_constants):
            if self._constant_digits.get(constant) != digits:
                self.library.set_constant(constant, mathlib.precise_constant(constant, digits))
                self._constant_digits[constant] = digits
        self._refresh_constants()

    def _refresh_constants(self) -> None:
        """Where the namespace still holds calc's own pi, tau or e from before the library's was last
        brought up to precision (after "undo", say), put the library's current one there instead, under its
        own name and under any name an import gave it. A pi of your own ("pi = 3") is left alone."""
        library = self.library
        for constant in mathlib.PRECISE_CONSTANTS:
            current = library.math_names[constant]
            installed = self._installed.get(constant)
            if installed is None or installed is current:
                continue
            if self.namespace.get(constant) is installed:
                self.namespace[constant] = current
            self._installed[constant] = current
        for name, constant in self._constant_aliases.items():
            current = library.math_names.get(constant)
            entry = self._imports.get(name)
            if entry is None or current is None or entry[1] is current or self.namespace.get(name) is not entry[1]:
                continue  # not imported (any more), already current, or reassigned since
            if not isinstance(entry[1], Decimal):
                continue  # the float library's, from before "decimal on"
            self.namespace[name] = current
            self._imports[name] = (entry[0], current)

    # ----------------------------------------------------------------------------------------
    # Evaluation
    # ----------------------------------------------------------------------------------------

    def evaluate(self, text: str) -> Outcome | None:
        """Evaluate one line. Returns None when there is nothing to show (blank input, a comment)."""
        text = text.strip()
        if not text:
            return None
        self._sync_library()

        # Imports and assignments are recognised in the raw input, before numbers and keywords
        # are rewritten, so module and variable names arrive exactly as typed.
        if is_import(text):
            return self.run_import(text)
        target, operator, source = self.split_assignment(text)
        if operator is not None and target is None and self.sum_mode:
            # "+= 5" would add ans + 5 to the total, when "5" was almost certainly meant
            raise CalcError(
                f'In sum mode every result is added to the total, so enter just the amount, not "{operator}="'
            )

        decimal = self.settings.decimal
        compiled = self._compile_line(target, operator, source, decimal=decimal)
        if compiled is None:
            return None  # the line held nothing but a comment
        for name in compiled.assigned:  # "(mod := 3)" gets the same checks as "mod = 3"
            self._check_target(name)
        self._use_constants(compiled)

        self.ops.fallback = None
        token = mathlib.FLOAT_MATH.set(None)
        try:
            value, inexact = self._run(compiled.code)
            float_math = mathlib.FLOAT_MATH.get() if decimal else None
        finally:
            mathlib.FLOAT_MATH.reset(token)
        # In float mode, Decimals left over from before "decimal off" (ans, variables) are quietly
        # turned into floats, which is expected there, so it isn't announced.
        fallback = self.ops.fallback if decimal else None

        if value is None and target is None:
            return Value(None)  # e.g. print(...): nothing to show, and ans is left alone, as in Python

        # results are only updated once evaluation has succeeded
        self.prev, self.ans = self.ans, value
        summed = None
        if target is not None:
            self.namespace[target] = value
            self._imports.pop(target, None)
            if operator is None and compiled.is_lambda and isinstance(value, FunctionType):
                self._definitions[target] = self._definition(source, value)
        elif self.sum_mode:
            summed = self._add_to_sum(value)
        self._publish_results()
        return Value(value, target, summed, fallback, float_math, inexact and _rounded_whole(value))

    def _definition(self, source: str, value: Any, typed_under: Mapping[str, Any] | None = None) -> Definition:
        settings = self.settings if typed_under is None else _settings_with(self.settings, typed_under)
        return Definition(source.strip(), value, settings.suffixes, settings.commas, settings.decimal)

    # ----------------------------------------------------------------------------------------
    # Variables (#21)
    # ----------------------------------------------------------------------------------------

    def run_import(self, text: str) -> list[Imported]:
        """Run an import statement, remembering each name's import line for "vars" and "save"."""
        imported = run_import(text, self.namespace, self.library.module, check=self._check_import_name)
        for item in imported:
            self._definitions.pop(item.name, None)
            if item.source == 'math' and item.target in mathlib.PRECISE_CONSTANTS and self.settings.decimal:
                # "from math import pi as P": P is pi at the precision setting, now and after "prec 50"
                self._constant_aliases[item.name] = item.target
                self._used_constants.add(item.target)
                self._bring_constants_up_to_date()
                self.namespace[item.name] = self.library.math_names[item.target]
            self._imports[item.name] = (import_line(item), self.namespace[item.name])
        return imported

    def variables(self) -> dict[str, Any]:
        """The user's variables (including imported names), in the order they were first made."""
        return {
            name: value
            for name, value in self.namespace.items()
            if not (name.startswith('__') and name.endswith('__'))
            and name not in RESULT_NAMES
            and not (name in self._installed and self._installed[name] is value)
        }

    def definition(self, name: str) -> str | None:
        """The lambda's source text, if the variable holds a lambda typed at the prompt."""
        found = self._lambda(name)
        return None if found is None else found.source

    def definition_settings(self, name: str) -> dict[str, Any] | None:
        """The settings the lambda was typed under (for "save"), if the variable holds a lambda typed at the prompt."""
        found = self._lambda(name)
        return None if found is None else found.typed_under()

    def _lambda(self, name: str) -> Definition | None:
        found = self._definitions.get(name)
        return found if found is not None and self.namespace.get(name) is found.value else None

    def import_of(self, name: str) -> str | None:
        """The import line, if the variable was bound by an import."""
        return _still_bound(self._imports, self.namespace, name)

    def delete(self, names: Sequence[str]) -> None:
        """Remove variables; a math name the user had reassigned goes back to the math version."""
        variables = self.variables()
        unknown = [name for name in names if name not in variables]
        if unknown:
            listed = ', '.join(f'"{name}"' for name in unknown)
            raise CalcError(
                f'There is no variable called {listed}'
                if len(unknown) == 1
                else f'There are no variables called {listed}'
            )
        for name in names:
            del self.namespace[name]
            self._definitions.pop(name, None)
            self._imports.pop(name, None)
            if name in self._installed:
                self.namespace[name] = self._installed[name]

    def define(self, name: str, source: str, typed_under: Mapping[str, Any] | None = None) -> None:
        """Set a variable to a lambda, from its source, without touching ans and prev (for "load").

        typed_under: the suffixes, commas and decimal settings it was typed under, so its literals mean what
        they meant then; None (a file saved by an older version) for the current settings. Anything but a
        lambda is refused, so a damaged or hand-edited file can't run other code when it's loaded."""
        name = self._check_target(name)
        settings = self.settings if typed_under is None else _settings_with(self.settings, typed_under)
        compiled = self._compile_line(name, None, source, decimal=settings.decimal, settings=settings)
        if compiled is None:
            raise CalcError('There is nothing to evaluate')
        if not compiled.plain_lambda:
            raise CalcError('not a lambda (only lambdas are loaded, and only ones whose defaults call nothing)')
        self._sync_library()
        self._use_constants(compiled)
        value, _ = self._run(compiled.code)
        self.namespace[name] = value
        self._imports.pop(name, None)
        self._definitions[name] = self._definition(source, value, typed_under)

    def set_variable(self, name: str, value: Any) -> None:
        name = self._check_target(name)
        self.namespace[name] = value
        self._definitions.pop(name, None)
        self._imports.pop(name, None)

    def snapshot(self) -> State:
        """Everything a line can change, for undo: variables, results and the sum."""
        return State(
            dict(self.namespace),
            self.ans,
            self.prev,
            self.sum_mode,
            self.sum_total,
            self.sum_entries,
            dict(self._definitions),
            dict(self._imports),
            dict(self._installed),
            self._installed_decimal,
            {name: copy.deepcopy(value) for name, value in self.namespace.items() if _small_container(value)},
        )

    def restore(self, state: State) -> None:
        for name, saved in state.contents.items():  # put back what was changed in place
            _refill(state.namespace[name], copy.deepcopy(saved))
        self.namespace = dict(state.namespace)
        self.ans, self.prev = state.ans, state.prev
        self.sum_mode, self.sum_total, self.sum_entries = state.sum_mode, state.sum_total, state.sum_entries
        self._definitions, self._imports = dict(state.definitions), dict(state.imports)
        self._installed, self._installed_decimal = dict(state.installed), state.installed_decimal
        # (the snapshot's namespace already holds the ans, prev and sum that went with it)
        self._sync_library()  # if the decimal setting changed since, the math names follow it
        self._refresh_constants()  # the snapshot may hold a pi from before "prec 50"

    # ----------------------------------------------------------------------------------------
    # The live preview (#56): see preview.py
    # ----------------------------------------------------------------------------------------

    def preview(self, text: str) -> Any:
        """What `text` would give, worked out without changing anything (or preview.NOT_PREVIEWED)."""
        return preview.preview(self, text)

    @property
    def installed(self) -> Mapping[str, Any]:
        """The math library's objects as they were put into the namespace (for the preview)."""
        return self._installed

    @property
    def constant_digits(self) -> Mapping[str, int]:
        """The precision each of pi, tau and e was last worked out at (for the preview)."""
        return self._constant_digits

    # ----------------------------------------------------------------------------------------
    # Running a line
    # ----------------------------------------------------------------------------------------

    def _run(self, code: CodeType) -> tuple[Any, bool]:
        """The value of `code`, and whether any arithmetic in it had to round."""
        with localcontext() as ctx, recursion_room():
            ctx.prec = self.settings.precision
            ctx.clear_flags()  # (a copy of the thread's context: it could have Inexact set already)
            value = eval(code, self.namespace)  # noqa: S307 - the calc prompt is a Python prompt
            if isinstance(value, Decimal):
                value = clean_decimal(value, ctx.prec)
            inexact = bool(ctx.flags[Inexact])
        return value, inexact

    def split_assignment(self, text: str) -> tuple[str | None, str | None, str]:
        """(target, operator, expression): "x += 5" -> ("x", "+", "5"); "-= 5" -> (None, "-", "5");
        "x = 5" -> ("x", None, "5"); anything else -> (None, None, text)."""
        if m := AUG_ASSIGN_PAT.match(text):
            target, operator, source = m.groups()
            if target is not None:
                target = self._check_target(target)
            return target, operator, source
        if m := ASSIGN_PAT.match(text):
            target, source = m.groups()
            return self._check_target(target), None, source
        return None, None, text

    @staticmethod
    def _check_import_name(name: str) -> None:
        """An import may bind a command word ("import time": time.time() still works), but not a name
        with a special meaning here, nor one of the calculator's own."""
        if name in RESERVED_NAMES:
            raise CalcError(f'"{name}" has a special meaning in this calculator: import it under another name')
        if name in INTERNAL_NAMES:
            raise CalcError(f'Names like "{name}" are reserved for the calculator\'s own use')

    def _check_target(self, target: str) -> str:
        """`target` as Python will see it, if it can be assigned to; otherwise CalcError.

        A command word ("width") can be a variable: on its own it still runs the command, so the mode says
        so when one is assigned."""
        if not target.isidentifier():
            raise CalcError(f'"{target}" is not a valid variable name')
        if keyword.iskeyword(target):
            raise CalcError(f'"{target}" is a Python keyword and cannot be used as a variable name')
        if target in RESERVED_NAMES:
            raise CalcError(
                f'"{target}" has a special meaning in this calculator and cannot be used as a variable name'
            )
        if target in _RESULT_MEANINGS:
            raise CalcError(
                f'"{target}" is always {_RESULT_MEANINGS[target]}, kept up to date by the calculator, so it can\'t'
                ' be assigned: use another name (or "+= 1" and so on to continue from the last result)'
            )
        if len(target) > 4 and target.startswith('__') and target.endswith('__'):
            raise CalcError(f'Names like "{target}" are reserved for the calculator\'s own use')
        # Python reads "ﬁ" as "fi" and "µ" (micro sign) as "μ" (Greek mu), so store it under that name
        return unicodedata.normalize('NFKC', target)

    def _compile_line(
        self, target: str | None, operator: str | None, source: str, *, decimal: bool, settings: Settings | None = None
    ) -> Compiled | None:
        """Rewrite and compile the expression part of a line. None when it holds only a comment.

        settings: the suffixes and commas to read it with (default: the current ones)."""
        expr, closers = rewrite(source, settings or self.settings, decimal=decimal)
        if not expr.strip():
            if target is not None or operator is not None:
                assigned = ' '.join(part for part in (target, f'{operator or ""}=') if part)
                raise CalcError(f'No value given after "{assigned}"')
            return None
        if operator is None:
            if target is None:
                reject_leading_operator(expr, source)
            return compile_expression(expr, closers)
        if target is None and self.ans is None:
            raise CalcError('There is no previous result to continue from')
        return compile_expression(f'{target or "ans"} {operator} ({close_brackets(expr, closers)})', '')

    def sum_stats(self) -> tuple[int, Decimal, Decimal, Decimal] | None:
        """The sum's entries: count, mean, min and max (None when there are none)."""
        if not self.sum_entries:
            return None
        amounts = [amount for amount, _ in self.sum_entries]
        with localcontext() as ctx:
            ctx.prec = self.settings.precision
            mean = clean_decimal(self.sum_total / len(amounts), ctx.prec)
        return len(amounts), mean, min(amounts), max(amounts)

    def _add_to_sum(self, value: Any) -> Decimal | None:
        amount = _summable(value, self.settings.precision)
        if amount is None:
            return None
        with localcontext() as ctx:
            ctx.prec = self.settings.precision
            self.sum_total = clean_decimal(self.sum_total + amount, ctx.prec)
        self.sum_entries = [*self.sum_entries, (amount, self.sum_total)]
        self._publish_results()
        return amount


# --------------------------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------------------------


def import_line(item: Imported) -> str:
    """The import statement that binds just `item`."""
    if item.source is None:
        return f'import {item.target} as {item.name}' if item.alias else f'import {item.target}'
    return f'from {item.source} import {item.target}' + (f' as {item.name}' if item.alias else '')


def _still_bound(made: dict[str, tuple[str, Any]], namespace: dict[str, Any], name: str) -> str | None:
    entry = made.get(name)
    return entry[0] if entry is not None and namespace.get(name) is entry[1] else None


def _settings_with(settings: Settings, typed_under: Mapping[str, Any]) -> Settings:
    """`settings` with the suffixes, commas and decimal settings a saved lambda was typed under (each checked,
    since the file may have been edited)."""
    suffixes = typed_under.get('suffixes', settings.suffixes)
    commas = typed_under.get('commas', settings.commas)
    decimal = typed_under.get('decimal', settings.decimal)
    if suffixes not in ('metric', 'financial') or not isinstance(commas, bool) or not isinstance(decimal, bool):
        raise CalcError('a damaged lambda (its settings are wrong)')
    return replace(settings, suffixes=suffixes, commas=commas, decimal=decimal)


def _summable(value: Any, precision: int) -> Decimal | None:
    """`value` as a Decimal that can be added to the running total, or None if it can't be."""
    if isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value if value.is_finite() else None
    if isinstance(value, int):
        return to_decimal(value, precision)  # type: ignore[return-value]  # (an int gives a Decimal)
    if isinstance(value, Fraction):
        return to_decimal(value, precision)  # type: ignore[return-value]  # rounded once, to the precision
    if isinstance(value, float):
        return Decimal(repr(value)) if math.isfinite(value) else None
    return None


def _rounded_whole(value: Any) -> bool:
    """A whole Decimal too long to write out at the precision (2**100 is 1.267650600228229401496703205E+30)."""
    if not isinstance(value, Decimal) or not value.is_finite():
        return False
    exponent = value.as_tuple().exponent
    return isinstance(exponent, int) and exponent > 0


def _small_container(value: Any) -> bool:
    """A list, dictionary, set or bytearray of plain values, with at most UNDO_CONTENTS_LIMIT items in all."""
    if type(value) not in _MUTABLE_CONTAINERS:
        return False
    budget = UNDO_CONTENTS_LIMIT
    stack = [value]
    seen: set[int] = set()
    while stack:
        item = stack.pop()
        if type(item) in _PLAIN_TYPES or isinstance(item, Decimal):
            continue
        if type(item) not in (*_MUTABLE_CONTAINERS, tuple, frozenset) or id(item) in seen:
            return False  # something else, or a container holding itself
        seen.add(id(item))
        budget -= len(item)
        if budget < 0:
            return False
        if isinstance(item, dict):
            stack.extend(item.keys())
            stack.extend(item.values())
        elif not isinstance(item, bytearray):
            stack.extend(item)
    return True


def _same_contents(a: Any, b: Any) -> bool:
    """Copies made by snapshot(): equal, and of the same types all the way down (1 == 1.0, but they differ)."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return len(a) == len(b) and all(k in b and _same_contents(v, b[k]) for k, v in a.items())
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(_same_contents(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, float) and math.isnan(a):
        return isinstance(b, float) and math.isnan(b)
    if isinstance(a, Decimal) and a.is_nan():
        return bool(b.is_nan())
    return bool(a == b)


def _refill(container: Any, saved: Any) -> None:
    """Put `saved` (a copy made by snapshot()) back into `container`, in place, so every name for it sees it."""
    if isinstance(container, (list, bytearray)):
        container[:] = saved
    else:
        container.clear()
        container.update(saved)
