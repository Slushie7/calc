"""Compiling a rewritten calc-mode expression (see rewrite.py), and the internal names it uses.

After rewriting, an expression is parsed, and its arithmetic, bitwise operators, subscripts and
calls are routed through the helpers in operators.py: "a // b" becomes "__arith__('//', a, b)",
"~a" "__bitnot__(a)", "x[i]" "x[__idx__(i)]" and "f(x)" "__callf__(f, x)". The helpers give
Python's answers with Decimals, and fall back to floats for the one operation or call Decimal
can't do.
"""

import ast
import sys
import threading
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from types import CodeType
from typing import Final

from ...errors import CalcError
from . import mathlib
from .tokenizer import BRACKET_PAIRS

# Internal names in the namespace. Numbers are rewritten as calls to the first two, e.g.
# "2*x" -> "__dec__('2')*x", so an expression holds its own literals and a lambda defined with
# one still works when it's called later. The rest are the helpers from operators.py.
DECIMAL_NAME: Final = '__dec__'
FLOAT_NAME: Final = '__flt__'
ARITHMETIC_NAME: Final = '__arith__'
BITWISE_NAME: Final = '__bitop__'
INVERT_NAME: Final = '__bitnot__'
INDEX_NAME: Final = '__idx__'
CALL_NAME: Final = '__callf__'
FACTORIAL_NAME: Final = '__fact__'  # "5!" becomes "__fact__(5)"
INTERNAL_NAMES: Final = frozenset(
    {
        DECIMAL_NAME,
        FLOAT_NAME,
        ARITHMETIC_NAME,
        BITWISE_NAME,
        INVERT_NAME,
        INDEX_NAME,
        CALL_NAME,
        FACTORIAL_NAME,
    }
)

_ARITHMETIC_SYMBOLS: Final[dict[type[ast.operator], str]] = {
    ast.Add: '+',
    ast.Sub: '-',
    ast.Mult: '*',
    ast.Div: '/',
    ast.FloorDiv: '//',
    ast.Mod: '%',
    ast.Pow: '**',
}

_BITWISE_SYMBOLS: Final[dict[type[ast.operator], str]] = {
    ast.BitAnd: '&',
    ast.BitOr: '|',
    ast.BitXor: '^',
    ast.LShift: '<<',
    ast.RShift: '>>',
}

# Builtins that look at the frame that called them, so calls to them are left alone rather than
# made from inside the call helper (globals() would return the helper module's globals)
_FRAME_BUILTINS: Final = frozenset({'globals', 'locals', 'vars', 'dir', 'eval', 'exec', 'breakpoint'})


@dataclass(frozen=True)
class Compiled:
    """A compiled expression, and what it reads and binds."""

    code: CodeType
    names: frozenset[str]  # every name it reads
    attributes: frozenset[tuple[str, str]]  # (name, attribute) pairs read, where the attribute is pi, tau or e
    assigned: frozenset[str] = frozenset()  # names it binds with ":="
    is_lambda: bool = False  # the whole expression is a lambda, maybe in brackets: "(lambda x: x + 1)"
    # a lambda whose default values call nothing and assign nothing, so making it runs no code ("load" needs one)
    plain_lambda: bool = False


# Every call goes through the call helper, which doubles the frames a recursive function typed at
# the prompt uses. Raising the limit to match keeps the depth such a function can reach at about
# 1,000. (The interpreter guards the C stack separately from this limit, so it's safe.)
_RECURSION_LIMIT: Final = 2_000


# The recursion limit belongs to the whole process, and the live preview evaluates on a thread of its own,
# so both threads may be inside recursion_room() at once. The first one in raises the limit and the last one
# out puts it back; without the count, one could put back 1,000 while the other relied on 2,000.
_room_lock = threading.Lock()
_room_users = 0
_room_saved = 0


@contextmanager
def recursion_room() -> Iterator[None]:
    """Run an expression with the recursion limit raised to _RECURSION_LIMIT (see above)."""
    global _room_users, _room_saved  # noqa: PLW0603 - one limit for the process, so one count
    with _room_lock:
        if _room_users == 0:
            _room_saved = sys.getrecursionlimit()
            sys.setrecursionlimit(max(_room_saved, _RECURSION_LIMIT))
        _room_users += 1
    try:
        yield
    finally:
        with _room_lock:
            _room_users -= 1
            if _room_users == 0:
                sys.setrecursionlimit(_room_saved)


def _helper_call(
    name: str, args: list[ast.expr], node: ast.AST, keywords: list[ast.keyword] | None = None
) -> ast.Call:
    """A call to one of the internal helpers, placed where `node` is.

    Every new node gets a location copied from the node it replaces, so ast.fix_missing_locations
    (which is recursive, and fails on long expressions) isn't needed.
    """
    function = ast.copy_location(ast.Name(name, ast.Load()), node)
    return ast.copy_location(ast.Call(function, args, keywords or []), node)


def _is_internal_call(node: ast.Call) -> bool:
    return isinstance(node.func, ast.Name) and (node.func.id in INTERNAL_NAMES or node.func.id in _FRAME_BUILTINS)


def _replacement(node: ast.expr) -> ast.expr | None:
    """The helper call that replaces `node`, or None if it stays as it is."""
    if isinstance(node, ast.BinOp):
        if (symbol := _ARITHMETIC_SYMBOLS.get(type(node.op))) is not None:
            name = ARITHMETIC_NAME
        elif (symbol := _BITWISE_SYMBOLS.get(type(node.op))) is not None:
            name = BITWISE_NAME
        else:
            return None  # "@"
        return _helper_call(name, [ast.copy_location(ast.Constant(symbol), node), node.left, node.right], node)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Invert):
        return _helper_call(INVERT_NAME, [node.operand], node)
    if isinstance(node, ast.Call) and not _is_internal_call(node):
        return _helper_call(CALL_NAME, [node.func, *node.args], node, node.keywords)
    return None


def _index_subscript(node: ast.Subscript) -> None:
    """Pass a subscript's index, or each bound of a slice, through the index helper, in place."""

    def wrap(value: ast.expr) -> ast.expr:
        if isinstance(value, ast.Slice):
            for bound in ('lower', 'upper', 'step'):
                part = getattr(value, bound)
                if part is not None:
                    setattr(value, bound, _helper_call(INDEX_NAME, [part], part))
            return value
        if isinstance(value, ast.Starred):
            return value
        return _helper_call(INDEX_NAME, [value], value)

    if isinstance(node.slice, ast.Tuple):  # x[1, 2:3]
        node.slice.elts = [wrap(item) for item in node.slice.elts]
    else:
        node.slice = wrap(node.slice)


def _route_operators(tree: ast.Expression) -> tuple[set[str], set[tuple[str, str]], set[str]]:  # noqa: PLR0912
    """Route arithmetic, bitwise operators, subscripts and calls through the helpers, in place:
    "a // b" -> "__arith__('//', a, b)", "~a" -> "__bitnot__(a)", "x[i]" -> "x[__idx__(i)]" and
    "f(x)" -> "__callf__(f, x)".

    Returns the names read, the (name, attribute) pairs read whose attribute is among PRECISE_CONSTANTS,
    and the names bound with ":=".

    Iterative rather than an ast.NodeTransformer, whose recursion fails on a long chain such as a
    pasted column of a thousand numbers added together. Each replacement is made in the node's
    actual parent, and the replacement is then visited in turn, so nested operations are reached.
    """
    names: set[str] = set()
    attributes: set[tuple[str, str]] = set()
    assigned: set[str] = set()
    stack: list[ast.AST] = [tree]
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Subscript):
            _index_subscript(node)
        elif isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Load):
                names.add(node.id)
        elif isinstance(node, ast.NamedExpr):
            assigned.add(node.target.id)
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.attr in mathlib.PRECISE_CONSTANTS:
                attributes.add((node.value.id, node.attr))
        for field, value in ast.iter_fields(node):
            if isinstance(value, ast.AST):
                replacement = _replacement(value) if isinstance(value, ast.expr) else None
                if replacement is not None:
                    setattr(node, field, replacement)
                stack.append(replacement or value)
            elif isinstance(value, list):
                for index, item in enumerate(value):
                    if isinstance(item, ast.AST):
                        replacement = _replacement(item) if isinstance(item, ast.expr) else None
                        if replacement is not None:
                            value[index] = replacement
                        stack.append(replacement or item)
    return names, attributes, assigned


def compile_expression(expr: str, closers: str) -> Compiled:
    """Compile `expr`, first closing any brackets left open (see close_brackets)."""
    try:
        tree = parse(close_brackets(expr, closers))
        is_lambda = isinstance(tree.body, ast.Lambda)
        plain_lambda = is_lambda and _runs_nothing_when_made(tree.body)
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', SyntaxWarning)
            names, attributes, assigned = _route_operators(tree)
            code = compile(tree, '<input>', 'eval')
    except RecursionError, MemoryError:
        raise CalcError('This expression is too long or too deeply nested for Python to compile') from None
    return Compiled(code, frozenset(names), frozenset(attributes), frozenset(assigned), is_lambda, plain_lambda)


def _runs_nothing_when_made(node: ast.expr) -> bool:
    """Whether making this lambda runs no code: its default values are only literals, names and operators."""
    assert isinstance(node, ast.Lambda)
    defaults = [*node.args.defaults, *(default for default in node.args.kw_defaults if default is not None)]
    for default in defaults:
        for part in ast.walk(default):
            if isinstance(part, (ast.NamedExpr, ast.Await, ast.Yield, ast.YieldFrom, ast.Lambda)):
                return False
            if isinstance(part, ast.Call) and not (
                isinstance(part.func, ast.Name) and part.func.id in (DECIMAL_NAME, FLOAT_NAME)
            ):
                return False
    return True


def close_brackets(expr: str, closers: str) -> str:
    """`expr` with the brackets left open closed ("(1+2" -> "(1+2)"); `closers` from missing_closers().

    Nothing is added when the expression ends with an opening bracket, since that would only
    manufacture an empty pair: "max(" is reported rather than turned into "max()".
    """
    if closers and not expr.rstrip().endswith(tuple(BRACKET_PAIRS)):
        return expr + closers
    return expr


def parse(expr: str, filename: str = '<input>') -> ast.Expression:
    """`expr` parsed as an expression, without Python's SyntaxWarnings (e.g. '"is" with a literal')."""
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', SyntaxWarning)
        return ast.parse(expr, filename, mode='eval')
