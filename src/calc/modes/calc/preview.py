"""The live preview of a calc-mode line (#56): what it would give, worked out while you type.

It runs on a background thread, and must never change anything or keep typing waiting, so:

- it only runs lines that can't do anything: no assignments or ":=", and calls only to calc's own
  math, the bit helpers and builtins known to be safe (so not print(), random.random(),
  L.append(...) or your own lambdas). "x = 2 + 3" previews 5 without assigning it.
- it works on a copy of the namespace, with operator helpers of its own, and never changes the math
  library: a constant not yet at the precision setting is worked out just for the preview.
- above 1,000 digits of precision it only runs lines that are quick at any size, since a function
  or a fractional power can take seconds there, and Decimal holds Python's lock while it works.
- it refuses to build, or show, anything of more than 10,000 items ("[0] * 10**9", "range(10**9)").
- it stops after PREVIEW_TIME_LIMIT: a comprehension or generator can loop for a long time without
  building anything big ("len([0 for a in 'x'*3000 for b in 'x'*3000])" runs nine million times).
"""

import ast
import sys
import time
from collections.abc import Callable, Mapping
from decimal import Decimal, localcontext
from types import CodeType, FrameType
from typing import TYPE_CHECKING, Any, Final

from . import mathlib
from .compiler import (
    DECIMAL_NAME,
    FACTORIAL_NAME,
    FLOAT_NAME,
    INTERNAL_NAMES,
    Compiled,
    close_brackets,
    compile_expression,
    parse,
    recursion_room,
)
from .imports import is_import
from .numfmt import clean_decimal
from .operators import Operators, RunningTotal
from .rewrite import rewrite

if TYPE_CHECKING:
    from .engine import Evaluator


class _NotPreviewed:
    """What Evaluator.preview gives for a line it won't (or can't) work out."""

    def __repr__(self) -> str:
        return 'NOT_PREVIEWED'


NOT_PREVIEWED: Final = _NotPreviewed()

# The most items (list items, characters) the preview will build or show: "[0] * 10**9" isn't
# worked out while you type
PREVIEW_MAX_ITEMS: Final = 10_000

# Above this precision, the preview only works out lines that are quick at any size (#56): a function
# or a power with a fractional exponent can take seconds there, and Decimal holds Python's lock while
# it works, so typing would wait for it.
PREVIEW_ALL_UP_TO: Final = 1000

# The longest the preview spends on a line. Loops in Python code (comprehensions, generators) are stopped
# when it runs out, by a trace function on the preview's own thread; the size limits above keep C-level work
# (a huge range summed, a list repeated) from starting at all.
PREVIEW_TIME_LIMIT: Final = 0.5  # seconds
_CHECK_EVERY: Final = 200  # trace events between looks at the clock


class _OutOfTime(Exception):
    """The preview took too long."""


def _time_limit(deadline: float) -> Callable[[FrameType, str, Any], Any]:
    """A trace function that raises _OutOfTime once `deadline` (on time.monotonic's clock) has passed."""
    events = 0

    def trace(frame: FrameType, event: str, arg: Any) -> Any:
        nonlocal events
        del frame, event, arg
        events += 1
        if events % _CHECK_EVERY == 0 and time.monotonic() > deadline:
            raise _OutOfTime
        return trace

    return trace


# what the preview may call besides calc's own math (the math library, round, divmod, pow, hex, bin,
# oct, the bit helpers, ...): builtins that can't change anything
_SAFE_BUILTINS: Final = frozenset(
    {'abs', 'min', 'max', 'int', 'float', 'len', 'complex', 'bool', 'str', 'range', 'list', 'tuple', 'sorted'}
)


def preview(engine: Evaluator, text: str) -> Any:
    """What `text` would give, worked out without changing anything; NOT_PREVIEWED when the line
    could do something (an import, ":=", or a call to anything but the known-safe functions), or
    isn't complete. "x = <expr>" previews <expr>, and "x += <expr>" what x would become.

    It runs on a background thread, so it uses its own copy of the namespace and its own operator
    helpers, and doesn't change the math library (a constant not yet at the precision setting is
    worked out just for the preview, or the line isn't previewed when that would take long).
    """
    try:
        prepared = _prepare(engine, text.strip())
        if prepared is None:
            return NOT_PREVIEWED
        code, namespace = prepared
        with localcontext() as ctx, recursion_room():
            ctx.prec = engine.settings.precision
            previous = sys.gettrace()  # (a debugger's, say: put back afterwards)
            sys.settrace(_time_limit(time.monotonic() + PREVIEW_TIME_LIMIT))  # this thread only
            try:
                value = eval(code, namespace)  # noqa: S307 - only safe calls, checked by _prepare
            finally:
                sys.settrace(previous)
            if isinstance(value, Decimal):
                value = clean_decimal(value, ctx.prec)
    except Exception:  # noqa: BLE001 - an incomplete, failing or slow line just has no preview
        return NOT_PREVIEWED
    return NOT_PREVIEWED if _too_big_to_show(value, PREVIEW_MAX_ITEMS) else value


def _prepare(engine: Evaluator, text: str) -> tuple[CodeType, dict[str, Any]] | None:
    """The code to run for the preview and the namespace to run it in, or None if it shouldn't run."""
    if not text or is_import(text):
        return None
    target, operator, source = engine.split_assignment(text)
    if operator is not None:
        if target is None and (engine.ans is None or engine.sum_mode):
            return None
        source = f'{target or "ans"} {operator} ({source})'
    expr, closers = rewrite(source, engine.settings, decimal=engine.settings.decimal)
    if not expr.strip():
        return None
    expr = close_brackets(expr, closers)
    tree = parse(expr, '<preview>')
    namespace = _namespace(engine)
    quick_only = engine.settings.precision > PREVIEW_ALL_UP_TO
    if not _safe_to_preview(tree, namespace, engine.installed) or (quick_only and not _quick_at_any_precision(tree)):
        return None
    compiled = compile_expression(expr, '')
    return (compiled.code, namespace) if _constants(engine, compiled, namespace, quick_only=quick_only) else None


def _constants(engine: Evaluator, compiled: Compiled, namespace: dict[str, Any], *, quick_only: bool) -> bool:
    """Put pi, e and tau at the current precision into the preview's namespace where the line uses
    them and they aren't yet. False when that can't be done quickly, or only by changing the math
    library (as "math.pi" would need)."""
    if not engine.settings.decimal:
        return True
    constants = set(mathlib.PRECISE_CONSTANTS)
    digits = engine.settings.precision
    stale = {name for name in constants if engine.constant_digits.get(name) != digits}
    module = engine.library.module
    if {attr for name, attr in compiled.attributes if engine.namespace.get(name) is module} & stale:
        return False
    for name in set(compiled.names) & stale:
        if namespace.get(name) is not engine.library.math_names.get(name):
            continue  # a variable of your own called pi
        if quick_only:
            return False
        namespace[name] = mathlib.precise_constant(name, digits)
    return True


def _namespace(engine: Evaluator) -> dict[str, Any]:
    """A copy of the namespace whose operator helpers belong to a fresh Operators, so the main
    thread's (and its float-fallback note) are never touched."""
    ops = Operators(max_repeat=PREVIEW_MAX_ITEMS)
    namespace = dict(engine.namespace)
    for name, value in namespace.items():
        if getattr(value, '__self__', None) is engine.ops:
            namespace[name] = getattr(ops, value.__func__.__name__)
    return namespace


def _too_big_to_show(value: Any, budget: int) -> bool:
    """Whether `value` holds more than `budget` items (counting into nested containers), so showing it
    would take long. Stops counting as soon as the budget is spent."""
    stack = [value]
    seen: set[int] = set()
    while stack:
        item = stack.pop()
        if isinstance(item, (str, bytes)):
            budget -= len(item)
        elif type(item) in (list, tuple, set, frozenset, dict):
            if id(item) in seen:  # a container holding itself is shown as [...]
                continue
            seen.add(id(item))
            budget -= len(item)
            stack.extend(item.items() if isinstance(item, dict) else item)
        else:
            budget -= 1
        if budget < 0:
            return True
    return False


def _quick_at_any_precision(tree: ast.Expression) -> bool:
    """No calls (but to the number constructors and factorial), and powers only to whole literal exponents."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if not (isinstance(node.func, ast.Name) and node.func.id in (DECIMAL_NAME, FLOAT_NAME, FACTORIAL_NAME)):
                return False
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow) and not _whole_literal(node.right):
            return False
    return True


def _whole_literal(node: ast.expr) -> bool:
    """ "__dec__('3')": a number typed as a whole number."""
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        node = node.operand
    if isinstance(node, ast.Constant):
        return isinstance(node.value, int)
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == DECIMAL_NAME
        and len(node.args) == 1
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
        and node.args[0].value.lstrip('-').isdigit()
    )


def _safe_to_preview(tree: ast.Expression, namespace: dict[str, Any], installed: Mapping[str, Any]) -> bool:
    """True when every call in `tree` is to a function known to be safe, and nothing is assigned."""
    for node in ast.walk(tree):
        if isinstance(node, (ast.NamedExpr, ast.Await, ast.Yield, ast.YieldFrom)):
            return False
        if isinstance(node, ast.Call) and not _safe_call(node.func, namespace, installed):
            return False
    return True


def _safe_call(function: ast.expr, namespace: dict[str, Any], installed: Mapping[str, Any]) -> bool:
    """Whether calling `function` can't change anything: it's still calc's own version of a safe name."""
    if isinstance(function, ast.Name):
        name = function.id
        if name in INTERNAL_NAMES or (name in _SAFE_BUILTINS and name not in namespace):
            return True
        if name == 'sum':
            return isinstance(namespace.get('sum'), RunningTotal)
        return name in installed and callable(installed[name]) and namespace.get(name) is installed[name]
    if isinstance(function, ast.Attribute) and isinstance(function.value, ast.Name) and function.value.id == 'math':
        module = installed.get('math')
        return (
            module is not None and namespace.get('math') is module and callable(getattr(module, function.attr, None))
        )
    return False
