"""Import statements typed at the calc prompt ("import statistics", "from fractions import Fraction")."""

import ast
import importlib
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Final

from ...errors import CalcError

_IMPORT_PAT: Final = re.compile(r'(?:import|from)\s')


@dataclass(frozen=True)
class Imported:
    """One name bound by an import statement."""

    name: str  # the name it is now available as
    target: str  # what was imported: a module ("os.path") or a name from one ("Fraction")
    source: str | None = None  # for "from X import ...": the module X
    alias: bool = False  # bound with "as"


def is_import(text: str) -> bool:
    return bool(_IMPORT_PAT.match(text))


def run_import(
    text: str, namespace: dict[str, Any], math_module: Any, *, check: Callable[[str], None] | None = None
) -> list[Imported]:
    """Run an import statement, binding the imported names in `namespace`.

    "math" refers to calc mode's own math (`math_module`), so that "import math"
    and "from math import sqrt" give the Decimal-aware versions rather than replacing them with
    float-only ones. Nothing is bound unless every name in the statement imports successfully.
    check: called with each name the statement would bind, before anything is imported; raises to refuse it.
    """
    try:
        tree = ast.parse(text)
    except SyntaxError:
        raise CalcError(f'Could not parse import statement "{text}"') from None
    if len(tree.body) != 1 or not isinstance(tree.body[0], (ast.Import, ast.ImportFrom)):
        raise CalcError(f'Could not parse import statement "{text}"')
    node = tree.body[0]
    if check is not None:
        for alias in node.names:
            check(alias.asname or alias.name.partition('.')[0])

    bindings = _bindings(node, math_module)
    for imported, obj in bindings:
        namespace[imported.name] = obj
    return [imported for imported, _ in bindings]


def _bindings(node: ast.Import | ast.ImportFrom, math_module: Any) -> list[tuple[Imported, Any]]:
    """What each name in an import statement would be bound to, importing what's needed."""
    bindings: list[tuple[Imported, Any]] = []
    if isinstance(node, ast.Import):
        for alias in node.names:
            module = _import_module(alias.name, math_module)
            if alias.asname:
                bindings.append((Imported(alias.asname, alias.name, alias=True), module))
            else:
                # like Python: "import os.path" binds "os"
                top = alias.name.partition('.')[0]
                bindings.append((Imported(top, alias.name), _import_module(top, math_module)))
        return bindings
    if node.level or node.module is None:
        raise CalcError('Relative imports are not supported')
    for alias in node.names:
        if alias.name == '*':
            raise CalcError('Wildcard imports are not supported - import names individually')
        obj = _import_from(node.module, alias.name, math_module)
        bindings.append((Imported(alias.asname or alias.name, alias.name, node.module, bool(alias.asname)), obj))
    return bindings


def _import_module(name: str, math_module: Any) -> Any:
    return math_module if name == 'math' else importlib.import_module(name)


def _import_from(module_name: str, attr: str, math_module: Any) -> Any:
    module = _import_module(module_name, math_module)
    try:
        return getattr(module, attr)
    except AttributeError:
        pass
    try:
        return importlib.import_module(f'{module_name}.{attr}')  # a submodule that isn't imported yet
    except ModuleNotFoundError:
        raise ImportError(f"cannot import name '{attr}' from '{module_name}'") from None
