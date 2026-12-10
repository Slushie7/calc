"""How calc mode displays values: numbers (through calc.display) and the containers that hold them."""

from decimal import Decimal
from fractions import Fraction
from typing import Any

from ...display import Request, Shown, clean_decimal, engineering, format_number, fraction_text, show_number
from ...errors import CalcError
from ...settings import Settings

__all__ = ['clean_decimal', 'engineering', 'format_number', 'format_value', 'show_value']


def format_value(value: Any, settings: Settings, request: Request | None = None) -> str:
    """The text calc mode shows (and copies) for a result."""
    return show_value(value, settings, request).text


def show_value(value: Any, settings: Settings, request: Request | None = None) -> Shown:
    """A result as calc mode shows it. A request ("as hex") applies to every number in a container."""
    if isinstance(value, str):
        if request is not None:
            raise CalcError(f'Only numbers can be shown {request}, not text')
        return Shown(value)
    if request is not None and request.kind != 'dec' and (value is None or isinstance(value, bool)):
        raise CalcError(f'Only numbers can be shown {request}, not {value}')
    if isinstance(value, Fraction) and request is None:
        return Shown(fraction_text(value, mixed=False))  # an exact Fraction someone asked for stays one: 7/12
    if isinstance(value, (int, float, Decimal, Fraction)) and not isinstance(value, bool):
        return show_number(value, settings, request=request)
    return Shown(_format(value, settings, top_level=True, active=set(), request=request))


def _format(value: Any, settings: Settings, *, top_level: bool, active: set[int], request: Request | None) -> str:
    """`value` formatted; numbers inside containers are formatted too, without comma grouping.

    active: the ids of the containers being formatted, so a list that contains itself is shown as
    "[1, [...]]" (as repr shows it) instead of recursing until Python gives up.
    """
    if value is None or isinstance(value, bool):
        return str(value)
    if isinstance(value, Fraction) and request is None:
        return fraction_text(value, mixed=False) if top_level else repr(value)
    if isinstance(value, complex) and request is not None and request.kind != 'dec':
        raise CalcError(f"Complex numbers can't be shown {request}")
    if isinstance(value, (int, float, Decimal, Fraction)):
        # commas inside a list would be ambiguous: [1,000, 2]
        return show_number(value, settings, request=request, grouping=top_level).display
    if request is not None and isinstance(value, str):
        raise CalcError(f'Only numbers can be shown {request}, not text')
    kind = type(value)
    if kind not in (list, tuple, set, frozenset, dict):
        return str(value) if top_level else repr(value)
    if id(value) in active:
        return '{...}' if kind is dict else '[...]'
    active.add(id(value))
    try:
        return _format_container(value, settings, active, request)
    finally:
        active.discard(id(value))


def _format_container(value: Any, settings: Settings, active: set[int], request: Request | None) -> str:
    def item(x: Any) -> str:
        return _format(x, settings, top_level=False, active=active, request=request)

    kind = type(value)
    if kind is list:
        return '[' + ', '.join(map(item, value)) + ']'
    if kind is tuple:
        items = list(map(item, value))
        return '(' + ', '.join(items) + (',' if len(items) == 1 else '') + ')'
    if kind is dict:
        return '{' + ', '.join(f'{item(key)}: {item(x)}' for key, x in value.items()) + '}'
    if not value:
        return f'{kind.__name__}()'
    inner = '{' + ', '.join(map(item, value)) + '}'
    return inner if kind is set else f'frozenset({inner})'
