"""Saved sets of calc-mode variables (#21): "save NAME", "load NAME", "saves", "delete NAME".

Each set is a JSON file in %APPDATA%\\calc\\vars, named after the set. Values are stored by type,
so that a Decimal comes back as a Decimal with every digit, and a tuple as a tuple:

    {"type": "decimal", "value": "1.25"}
    {"type": "list", "items": [...]}
    {"type": "dict", "items": [[key, value], ...]}      (keys needn't be strings)
    {"type": "lambda", "source": "lambda n: n * 2"}     (run again when loaded)
    {"type": "import", "line": "import statistics"}     (likewise)

Nothing is saved or loaded automatically.
"""

import contextlib
import datetime as dt
import json
import os
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path
from typing import Any, Final, cast

from ...errors import CalcError
from ...numbers import MAX_INT_DIGITS, int_text

_FORMAT_VERSION: Final = 1
_NAME_PAT: Final = re.compile(r'[\w-]{1,64}')
# names Windows keeps for devices, even with an extension: "con.json" would be the console
_DEVICE_NAMES: Final = frozenset(
    {'con', 'prn', 'aux', 'nul'} | {f'{port}{n}' for port in ('com', 'lpt') for n in '123456789'}
)
_MAX_DEPTH: Final = 100  # nesting deeper than this isn't saved (and JSON couldn't read it back)

type Encoded = dict[str, Any]


class Unsaveable(Exception):
    """A value of a type that can't be saved."""


# ----------------------------------------------------------------------------------------------
# Values
# ----------------------------------------------------------------------------------------------


_SCALARS: Final[dict[type, str]] = {
    bool: 'bool',
    int: 'int',
    float: 'float',
    Decimal: 'decimal',
    Fraction: 'fraction',
    complex: 'complex',
    str: 'str',
}
_INT_PAT: Final = re.compile(r'[-+]?\d+', flags=re.ASCII)


def _read_int(text: str) -> int:
    """An int saved as its digits. Through Decimal, since int() refuses more than 4,300 digits."""
    if not _INT_PAT.fullmatch(text) or len(text) > MAX_INT_DIGITS + 1:
        raise ValueError(f'not a whole number of up to {MAX_INT_DIGITS:,} digits')
    return int(Decimal(text))


_READERS: Final[dict[str, Callable[[str], Any]]] = {
    'int': _read_int,
    'float': float,
    'decimal': Decimal,
    'fraction': Fraction,
    'complex': complex,
    'str': str,
}
_CONTAINERS: Final[dict[str, type]] = {'list': list, 'tuple': tuple, 'set': set, 'frozenset': frozenset}


def encode(value: Any, depth: int = 0) -> Encoded:
    """`value` as JSON-ready data. Raises Unsaveable for anything that isn't a number, text, a
    true/false/None, or a list, tuple, set or dictionary of those."""
    if depth > _MAX_DEPTH:
        raise Unsaveable('nested too deeply')
    if value is None:
        return {'type': 'none'}
    kind = _SCALARS.get(type(value))
    if kind == 'bool':
        return {'type': 'bool', 'value': value}
    if kind is not None:
        # repr for floats and complex numbers, which round-trip that way; text for big ints, which
        # some JSON readers would round
        if kind in ('float', 'complex'):
            text = repr(value)
        elif kind == 'int':
            text = int_text(value)
        else:
            text = str(value)
        return {'type': kind, 'value': text}
    name = type(value).__name__
    if _CONTAINERS.get(name) is type(value):
        return {'type': name, 'items': [encode(item, depth + 1) for item in cast(Iterable[Any], value)]}
    if type(value) is dict:
        return {'type': 'dict', 'items': [[encode(k, depth + 1), encode(v, depth + 1)] for k, v in value.items()]}
    raise Unsaveable(name)


def decode(data: Any) -> Any:
    """The value `data` holds. Raises ValueError for anything malformed."""
    if not isinstance(data, dict) or not isinstance(data.get('type'), str):
        raise ValueError('not a saved value')
    kind, raw = data['type'], data.get('value')
    if kind == 'none':
        return None
    if kind == 'bool' and isinstance(raw, bool):
        return raw
    reader = _READERS.get(kind)
    if reader is not None and isinstance(raw, str):
        try:
            return reader(raw)
        except (InvalidOperation, TypeError, ZeroDivisionError) as error:
            raise ValueError(str(error)) from None
    try:
        if kind in _CONTAINERS:
            return _CONTAINERS[kind](decode(item) for item in _items(data))
        if kind == 'dict':
            pairs = _items(data)
            if not all(isinstance(pair, list) and len(pair) == 2 for pair in pairs):
                raise ValueError('bad dictionary')
            return {decode(k): decode(v) for k, v in pairs}
    except TypeError as error:  # an unhashable set item or key
        raise ValueError(str(error)) from None
    raise ValueError(f'unknown or malformed kind "{kind}"')


def _described(path: Path) -> SavedSet:
    count, saved = 0, None
    with contextlib.suppress(OSError, ValueError, KeyError, TypeError, RecursionError):
        content = json.loads(path.read_text(encoding='utf-8-sig'))
        count = len(content['variables'])
        saved = dt.datetime.fromisoformat(content['saved'])
    return SavedSet(path.stem, count, saved)


def _items(data: dict[str, Any]) -> list[Any]:
    items = data.get('items')
    if not isinstance(items, list):
        raise ValueError('missing items')
    return items


# ----------------------------------------------------------------------------------------------
# Files
# ----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SavedSet:
    name: str
    count: int  # how many variables it holds
    saved: dt.datetime | None  # when, if the file says


class SaveStore:
    """The folder of saved sets."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def path(self, name: str) -> Path:
        if not _NAME_PAT.fullmatch(name):
            raise CalcError(
                f'"{name}" can\'t be used as a name for saved variables: use letters, digits, "-" and "_" only'
            )
        if name.lower() in _DEVICE_NAMES:
            raise CalcError(f'"{name}" can\'t be used as a name for saved variables: Windows keeps it for a device')
        return self.directory / f'{name}.json'

    def exists(self, name: str) -> bool:
        return self.path(name).is_file()

    def find(self, name: str) -> SavedSet | None:
        """The saved set called `name` (how many variables, when it was saved), or None if there isn't one."""
        path = self.path(name)
        return _described(path) if path.is_file() else None

    def write(self, name: str, variables: dict[str, Encoded], now: dt.datetime) -> None:
        """Save `variables` as `name`, replacing any set of that name. Raises CalcError if it can't."""
        path = self.path(name)
        content = {'version': _FORMAT_VERSION, 'saved': now.isoformat(timespec='seconds'), 'variables': variables}
        temporary = path.with_suffix('.tmp')
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(content, indent=2, ensure_ascii=False), encoding='utf-8')
            os.replace(temporary, path)
        except OSError as error:
            with contextlib.suppress(OSError):
                temporary.unlink()
            raise CalcError(f'Could not save to {path} ({error.strerror or error})') from None

    def read(self, name: str) -> dict[str, Any]:
        """The saved set's variables, still encoded. Raises CalcError if there's no such set or it's damaged."""
        path = self.path(name)
        try:
            text = path.read_text(encoding='utf-8-sig')
        except FileNotFoundError:
            raise CalcError(f'There are no saved variables called "{name}" ({self.listing_hint()})') from None
        except OSError as error:
            raise CalcError(f'Could not read {path} ({error.strerror or error})') from None
        try:
            variables = json.loads(text)['variables']
            if not isinstance(variables, dict):
                raise TypeError
        except ValueError, KeyError, TypeError, RecursionError:
            raise CalcError(f'The saved variables in {path} are damaged') from None
        return variables

    def delete(self, name: str) -> None:
        path = self.path(name)
        try:
            path.unlink()
        except FileNotFoundError:
            raise CalcError(f'There are no saved variables called "{name}" ({self.listing_hint()})') from None
        except OSError as error:
            raise CalcError(f'Could not delete {path} ({error.strerror or error})') from None

    def sets(self) -> list[SavedSet]:
        """Every saved set, by name."""
        return [_described(path) for path in self._files()]

    def listing_hint(self) -> str:
        names = [saved.name for saved in self.sets()]
        if not names:
            return 'nothing has been saved yet'
        return 'saved: ' + ', '.join(names)

    def _files(self) -> Iterator[Path]:
        try:
            paths = sorted(self.directory.glob('*.json'), key=lambda path: path.stem.lower())
        except OSError:
            return
        yield from (path for path in paths if _NAME_PAT.fullmatch(path.stem))
