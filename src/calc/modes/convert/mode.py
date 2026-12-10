"""Convert mode: unit conversions for length, mass, volume, time, speed, temperature, area, energy, power,
pressure, data size, angle, frequency and force."""

import difflib
import itertools
import math
import re
from collections.abc import Sequence
from dataclasses import replace
from fractions import Fraction
from typing import ClassVar, Final

from ... import lexing, style
from ...commands import Command
from ...completion import Suggestion, matching
from ...display import Request, Shown, format_number, raw_text, rounded_for_display, show_number
from ...errors import CalcError
from ...lexing import Fragments
from ...numbers import UNSIGNED_NUMBER, parse_number
from ...settings import DEFAULT_PRECISION, Settings, show_places
from ..base import Mode, Output
from .units import (
    BASE_UNITS,
    CATEGORIES,
    UNITS,
    Unit,
    case_matches,
    convert,
    find_unit,
    normalize,
    settle_kinds,
    stand_in_kinds,
    units_in,
)

# A number, without a sign: a mixed number ("1 1/2"), a simple fraction ("1/2"), or digits with
# optional grouping commas/underscores and an optional fraction or exponent.
_NUMBER: Final = rf'[-+]?{UNSIGNED_NUMBER}'
_NUMBER_PAT: Final = re.compile(UNSIGNED_NUMBER)
# "to", "in" or "->" between what's converted and what it's converted to; "in" is also the inch, so where a
# line has several, the first that leaves a valid amount before it and valid units after it is the one meant
_TO_PAT: Final = re.compile(r'(?<=\s)(?:to|in|->)(?=\s)', flags=re.IGNORECASE)
_AGAIN_PAT: Final = re.compile(r'^\s*(?:to|in|->)\s+(?P<target>.+?)\s*$', flags=re.IGNORECASE)
# "5 ft + 3 in", "1 h - 10 min": amounts added or subtracted (spaces around the sign, so 1e-3 and the hyphen
# in "pound-force" aren't taken for one)
_PLUS_MINUS_PAT: Final = re.compile(r'\s+([+-])\s+')
# an arithmetic expression for the number ("2*3 m", "(1+2) ft", "ans m"), then the unit
_EXPRESSION_PAT: Final = re.compile(r'^(?P<expr>(?:ans\b|[\d.,_\s()*/×÷+-])+?)\s*(?P<unit>[^\d\s.()*/×÷+-].*)$', re.I)
_EXPRESSION_TOKEN_PAT: Final = re.compile(
    rf'\s*(?:(?P<number>{UNSIGNED_NUMBER})|(?P<ans>ans)\b|(?P<op>[-+*/×÷()]))', re.I
)

_INPUT_FORMAT: Final = '<number> <unit> to <unit>'

type Amount = tuple[Fraction, Unit]


def _parse_amounts(text: str) -> list[Amount]:
    """One or more numbers with units, as in "5 ft 9 in", "5'9\"" or "1 h 30 min".

    A new amount starts at a number after a space or a quote mark, so units with digits in
    them ("cm3") still work. Where that leaves several ways to split the text, the first that
    gives valid units throughout is used.
    """
    text = text.strip()
    starts = [m.start() for m in re.finditer(r'(?<=[\s\'"])[\d.]', text)]

    def parse(position: int) -> list[Amount] | None:
        number = _NUMBER_PAT.match(text, position)
        if number is None:
            return None
        ends = [start for start in starts if start > number.end()] + [len(text)]
        for end in ends:
            unit_text = text[number.end() : end]
            if not unit_text.strip() or (unit := find_unit(unit_text)) is None:
                continue
            if end == len(text):
                return [(parse_number(number.group()), unit)]
            if (rest := parse(end)) is not None:
                return [(parse_number(number.group()), unit), *rest]
        return None

    amounts = parse(0)
    if amounts is None:
        # report the first piece whose unit isn't known ("inz" in "5 ft 9 inz")
        for start, end in itertools.pairwise([0, *starts, len(text)]):
            number = _NUMBER_PAT.match(text, start)
            unit_text = text[number.end() : end] if number else ''
            if number is None or not unit_text.strip():
                if start == 0:
                    raise CalcError(f'Expected {_INPUT_FORMAT}, e.g. "5 km to mi"')
                continue
            _unit(unit_text)  # raises "Unknown unit", with suggestions, if it is one
        raise CalcError(f'Expected numbers with units, e.g. "5 ft 9 in to cm", not "{text}"')
    _check_same_kind([unit for _, unit in amounts], 'add')
    return amounts


def _number_expression(text: str, ans: Fraction | None) -> Fraction:
    """The value of an expression of numbers, "ans", + - * / and brackets ("2*3", "(1+2)/4"), exactly."""
    tokens: list[tuple[str, str]] = []
    position = 0
    text = text.strip()
    while position < len(text):
        m = _EXPRESSION_TOKEN_PAT.match(text, position)
        if m is None or not m.group().strip():
            raise CalcError(f'Expected a number before the unit, not "{text}"')
        kind = m.lastgroup or ''
        tokens.append((kind, m.group(kind)))
        position = m.end()
    tokens.append(('end', ''))
    index = 0

    def peek() -> tuple[str, str]:
        return tokens[index]

    def take() -> tuple[str, str]:
        nonlocal index
        index += 1
        return tokens[index - 1]

    def expression() -> Fraction:
        value = term()
        while peek()[1] in ('+', '-'):
            value = value + term() if take()[1] == '+' else value - term()
        return value

    def term() -> Fraction:
        value = factor()
        while peek()[1] in ('*', '/', '×', '÷'):
            symbol = take()[1]
            right = factor()
            if symbol in ('/', '÷') and not right:
                raise CalcError('Division by zero')
            value = value * right if symbol in ('*', '×') else value / right
        return value

    def factor() -> Fraction:
        kind, typed = take()
        if typed in ('+', '-'):
            value = factor()
            return -value if typed == '-' else value
        if typed == '(':
            value = expression()
            if take()[1] != ')':
                raise CalcError(f'Expected ")" in "{text}"')
            return value
        if kind == 'number':
            return parse_number(typed)
        if kind == 'ans':
            if ans is None:
                raise CalcError('There is no previous result yet, so "ans" has no value')
            return ans
        raise CalcError(f'Expected a number in "{text}"')

    value = expression()
    if peek()[0] != 'end':
        raise CalcError(f'Expected an operator between the numbers in "{text}"')
    return value


def _split_signs(text: str) -> list[str]:
    """`text` split at each + or - with spaces around it that's outside brackets: [amount, sign, amount, ...]
    ("(1 + 2) * 2 ft" is one amount)."""
    pieces: list[str] = []
    start = 0
    for m in _PLUS_MINUS_PAT.finditer(text):
        if text.count('(', 0, m.start()) == text.count(')', 0, m.start()):
            pieces += [text[start : m.start()], m.group(1)]
            start = m.end()
    return [*pieces, text[start:]]


def _parse_source(text: str, ans: Fraction | None) -> list[Amount]:
    """What's to be converted: "5 ft 9 in", "-5 ft 9 in", "5 ft + 3 in", "2*3 m", "ans m", or a unit on its own
    ("km", which is 1 km)."""
    text = text.strip()
    if (unit := find_unit(text)) is not None and not text[:1].isdigit():
        return [(Fraction(1), unit)]  # "km to mi"
    pieces = _split_signs(text)  # [amount, sign, amount, sign, ...]
    amounts: list[Amount] = []
    for index in range(0, len(pieces), 2):
        piece = pieces[index].strip()
        negative = index > 0 and pieces[index - 1] == '-'
        m = _EXPRESSION_PAT.match(piece)
        if m is not None and _is_expression(m):  # "2*3 m": the expression has any sign in it
            found = [(_number_expression(m.group('expr'), ans), _unit(m.group('unit')))]
        else:
            if piece[:1] in ('+', '-'):  # "-5 ft 9 in" is minus all of it
                negative ^= piece[0] == '-'
                piece = piece[1:].lstrip()
            found = _parse_amounts(piece)
        amounts += [(-value, unit) if negative else (value, unit) for value, unit in found]
    _check_same_kind([unit for _, unit in amounts], 'add')
    return amounts


def _is_expression(m: re.Match[str]) -> bool:
    """An amount with arithmetic in its number ("2*3 m", "ans m"), rather than "5 ft 9 in" or "1 1/2 cup"."""
    expr = m.group('expr')
    return bool(re.search(r'[*×÷()]|\bans\b', expr, flags=re.I)) or bool(re.search(r'\d\s*[-+]\s*\d', expr))


def _parse_targets(text: str) -> list[Unit]:
    """One unit ("cm"), or several to split the result into ("ft in", "h min s"), largest first."""
    if (unit := find_unit(text)) is not None:
        return [unit]
    words = [word for word in re.split(r'[\s,+]+', text.strip()) if word and word.lower() != 'and']
    units: list[Unit] = []
    while words:
        for length in range(len(words), 0, -1):
            if (unit := find_unit(' '.join(words[:length]))) is not None:
                units.append(unit)
                del words[:length]
                break
        else:
            _unit(words[0])  # raises with "Unknown unit" and suggestions
    _check_same_kind(units, 'split a result into')
    if len(set(units)) < len(units):
        raise CalcError('Each unit can only appear once')
    return sorted(units, key=lambda unit: unit.factor, reverse=True)


def _check_same_kind(units: list[Unit], action: str) -> None:
    """Refuse units of different kinds, unless some can be taken as units they also stand for ("1 cup 2 oz": fluid
    ounces), which _settle_kinds does once the whole line is read."""
    if len(units) < 2:
        return
    kinds = {unit.category for unit in units}
    if len(kinds) > 1 and settle_kinds(units) is None:
        listed = style.choices([f'{unit.symbol} ({unit.category})' for unit in units], 'and', quote=False)
        raise CalcError(f"Can't {action} different kinds of unit: {listed}")
    if 'temperature' in kinds:
        raise CalcError(f"Can't {action} temperatures, since their scales start at different points")


class ConvertMode(Mode):
    name: ClassVar[str] = 'convert'
    aliases: ClassVar[tuple[str, ...]] = ('conv',)
    title: ClassVar[str] = 'Unit Converter'
    summary: ClassVar[str] = 'converts units: lengths, masses, temperatures, energy, pressure, data sizes and more'

    extra_settings: ClassVar[tuple[str, ...]] = ('commas', 'prec')  # they shape the results here too

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self.last: tuple[Fraction, Unit] | None = None  # the last result, for "to <unit>"
        # the last line's amounts and target units (None for an overview), for "as fraction" on its own
        self._last_line: tuple[list[Amount], list[Unit] | None] | None = None

    @property
    def prompt(self) -> str:
        return 'convert >>> '

    def commands(self) -> Sequence[Command]:
        return (
            Command(
                ('units',),
                'list the units of one kind and the names each can be typed as ("units all": every kind)',
                self._list_units,
                '[kind|all]',
                lambda: [*((category, f'{category} units') for category in CATEGORIES), ('all', 'every unit')],
            ),
            Command(('kinds',), 'list the kinds of unit that can be converted', self._list_kinds),
        )

    def status(self) -> list[str]:
        return [f'Enter {style.cmd(_INPUT_FORMAT)}, e.g. {style.cmd("5 km to mi")}']

    def help_lines(self) -> list[str]:
        c, d = style.cmd, style.dim
        return [
            style.heading('Convert mode'),
            f'Enter {c(_INPUT_FORMAT)}. Without {c("to <unit>")}, the value is shown in the common units of its',
            f'kind. {c("to <unit>")} on its own converts the last result again.',
            *style.table(
                [
                    [c('5 km to mi'), d('-> 3.106855961186669848087170922 mi')],
                    [c('72 F to C'), d('-> 22.22222222222222222222222222 °C')],
                    [c('1/2 cup to mL'), d('fractions work too')],
                    [c('5 ft 9 in to cm'), d('-> 175.26 cm: amounts of the same kind are added; 5\'9" works too')],
                    [c('175 cm to ft in'), d('-> 5 ft 8.897... in: several units split the result')],
                    [c('65 mph'), d('65 mph in m/s, km/h, ft/s and knots')],
                    [c('to km/h'), d('the last result in km/h ("in km/h" too)')],
                    [c('5 km in mi'), d('"in" works as well as "to"')],
                    [c('5 ft + 3 in to cm'), d('amounts added (or subtracted with "-")')],
                    [c('2*3 m to ft'), d('arithmetic in the number: * / + - and brackets')],
                    [c('ans m to ft'), d("the last result's number, in other units")],
                    [c('km to mi'), d('a unit on its own is 1 of it')],
                ]
            ),
            '',
            f'Kinds of unit: {style.choices([style.name(kind) for kind in CATEGORIES], "and", quote=False)}.',
            f'Enter {c("kinds")} (or just {c("units")}) for an overview, {c("units <kind>")} to list one kind,'
            f' or {c("units all")} for every unit.',
            'US gallons, pints and fluid ounces are the defaults; the imperial ones are "imp gal", "imp pt" and',
            '"imp fl oz". A unit that can only mean another kind in a line is taken as that, and the result says so:',
            f'{c("16 oz to mL")} is fluid ounces (US), and {c("10 lb to N")} pounds-force (also ozf and kgf).'
            ' "fl oz" is always a volume.',
            "Every factor is an exact definition (only the radian, 180/π degrees, can't be, and it uses",
            f'π to more digits than the precision), so the only rounding is to the precision setting ({c("prec")}) at'
            f' the end. {c("commas on")} groups',
            'digits here too. When a result is split into units, a last part that rounds up to a whole unit carries:'
            ' 6 ft 0 in, not 5 ft 12 in.',
            'Unit names are matched without regard to case, except where case tells units apart: MB is megabytes',
            'and Mb megabits, mW milliwatts and MW megawatts, cal the small calorie and Cal the food one. A name that',
            'could be either, such as "mb", is an error that names both. kB, MB, GB are powers of 1,000 bytes;',
            'KiB, MiB, GiB powers of 1,024. Arcminutes and arcseconds are spelled out (\' and " are feet and inches).',
            f'{c("as fraction 16")} (or {c("as / 16")}) shows a result to the nearest 1/16, over 16 (8/16, not 1/2;'
            f' add {c("reduce")} for that): {c("175 cm to ft in as fraction 16")}.',
            '',
            style.heading('Convert mode commands'),
            *style.table([[c(command.signature), command.summary] for command in self.commands()]),
        ]

    # ----------------------------------------------------------------------------------------
    # Completion
    # ----------------------------------------------------------------------------------------

    def suggestions(self, text: str, explicit: bool) -> list[Suggestion]:
        """Units: any unit after a number, and units of the same kind after "to"."""
        if again := re.match(r'^\s*(?:to|->)\s+(.*)$', text, flags=re.IGNORECASE):
            source = self.last[1] if self.last else None
            return self._unit_suggestions(again.group(1), source)
        # after the last amount's number: "5 ft 9 i" completes "i", and "5 cm3 to " offers volumes (a digit in a
        # unit, as in cm3, doesn't start an amount)
        starts = list(re.finditer(rf'(?:^|(?<=[\s\'"])){_NUMBER}', text))
        if not starts:
            return []
        rest = text[starts[-1].end() :].lstrip()
        if target := re.match(r'^(?P<source>.+?)\s+(?:to|in|->)\s+(?P<partial>.*)$', rest, flags=re.IGNORECASE):
            return self._unit_suggestions(target.group('partial'), find_unit(target.group('source')))
        if not rest and not text[-1:].isspace() and not explicit:
            return []  # still typing the number
        if find_unit(rest.strip()) is not None and rest.endswith(' '):
            return [Suggestion('to', 0, 'convert to another unit')]
        return self._unit_suggestions(rest, None)

    @staticmethod
    def _unit_suggestions(partial: str, source: Unit | None) -> list[Suggestion]:
        units: Sequence[Unit]
        if source is None:
            units = UNITS
        else:  # its own kind first, then any it can also be taken as (volumes and forces after oz)
            kinds = [source.category, *stand_in_kinds(source)]
            units = [unit for kind in kinds for unit in units_in(kind) if unit is not source]
        return matching(partial.lstrip(), ((unit.symbol, unit.name) for unit in units))

    # ----------------------------------------------------------------------------------------
    # Evaluation
    # ----------------------------------------------------------------------------------------

    def evaluate(self, text: str, request: Request | None = None) -> Output | None:
        if not text.strip():
            return None
        if (again := _AGAIN_PAT.match(text)) and _converts_last(text, again.group('target')):
            if self.last is None:
                raise CalcError('There is no previous result to convert')
            value, source = self.last
            return self._convert([(value, source)], _parse_targets(again.group('target')), request)
        amounts, targets = self._read(text)
        if targets is None:
            return self._overview(amounts, request)
        return self._convert(amounts, targets, request)

    def _read(self, text: str) -> tuple[list[Amount], list[Unit] | None]:
        """A line's amounts and the units to convert them to (None for an overview in the common units)."""
        text = text.strip()
        if re.search(r'\s(?:to|->)$', text, flags=re.IGNORECASE):  # (a line can end with "in", the inch)
            raise CalcError('Expected a unit after "to", e.g. "5 km to mi"')
        ans = self.last[0] if self.last is not None else None
        errors: list[tuple[bool, CalcError]] = []  # (after "to" rather than "in", the error)
        for m in _TO_PAT.finditer(text):
            try:
                return _parse_source(text[: m.start()], ans), _parse_targets(text[m.end() :])
            except CalcError as error:  # try the next one: "5 in in cm" is 5 inches in cm
                errors.append((m.group().lower() != 'in', error))
        try:
            return _parse_source(text, ans), None
        except CalcError as error:
            if not errors:
                raise
            # the error that explains most: after a "to" if there was one ("5 km to qqq"), else the first
            raise next((found for after_to, found in errors if after_to), errors[0][1]) from error

    def snapshot(self) -> object:
        return (self.last, self._last_line)

    def restore(self, state: object) -> None:
        assert isinstance(state, tuple)
        self.last, self._last_line = state

    def status_items(self) -> list[str]:
        items = []
        if self.last is not None:
            value, unit = self.last
            items.append(f'last result {self._format(value)} {unit.symbol}')
        if self.settings.places is not None:
            items.append(f'places {show_places(self.settings)}')
        if self.settings.precision != DEFAULT_PRECISION:
            items.append(f'prec {self.settings.precision}')
        if self.settings.commas:
            items.append('commas')
        return items

    def highlight(self, text: str) -> Fragments:
        return highlight_convert(text)

    def redisplay(self, request: Request) -> Output | None:
        if self._last_line is None:
            raise CalcError(f'There is no result to show {request}')
        amounts, targets = self._last_line
        if targets is None:
            return self._overview(amounts, request)
        return self._convert(amounts, targets, request)

    def _format(self, value: Fraction) -> str:
        """Round once, to the precision setting, and format like calc mode (but never in hex/eng)."""
        return format_number(value, self.settings, use_format=False)

    def _show(self, value: Fraction, request: Request | None) -> Shown:
        return show_number(value, self.settings, request=request, use_format=False, mixed=True)

    def _describe(self, amounts: list[Amount]) -> str:
        """How the input is shown: "5 ft 9 in", "-5 ft 9 in" for a negative one, or "1 h - 10 min" when the
        amounts' signs differ."""
        negative = len(amounts) > 1 and all(value <= 0 for value, _ in amounts) and any(v for v, _ in amounts)
        if negative:
            return '-' + ' '.join(f'{self._format(-value)} {unit.symbol}' for value, unit in amounts)
        if len(amounts) > 1 and any(value < 0 for value, _ in amounts):
            text = f'{self._format(amounts[0][0])} {amounts[0][1].symbol}'
            for value, unit in amounts[1:]:
                text += f' {"-" if value < 0 else "+"} {self._format(abs(value))} {unit.symbol}'
            return text
        return ' '.join(f'{self._format(value)} {unit.symbol}' for value, unit in amounts)

    def _single(self, amounts: list[Amount], result: Fraction, target: Unit, request: Request | None) -> Output:
        self.last = (result, target)
        shown = self._show(result, request)
        text = f'{self._describe(amounts)} = {style.value(shown.display)} {target.symbol}'
        if shown.note:
            text += '\n' + style.dim(f'({shown.note})')
        if target.category == 'temperature' and target.to_base(result) < 0:
            text += '\n' + style.problem('(that is below absolute zero)')
        return Output(text, shown.text, value=result, raw=raw_text(result, self.settings.precision))

    @property
    def _digits(self) -> int:
        """The precision results are shown at (for the radian, whose factor depends on it)."""
        return self.settings.precision

    def _convert(self, amounts: list[Amount], targets: list[Unit], request: Request | None = None) -> Output:
        line = (amounts, targets)  # as typed: "as fraction" on its own reads it again, and notes any guess again
        amounts, targets, note = _settle_kinds(amounts, targets)
        return _with_note(self._convert_settled(line, amounts, targets, request), note)

    def _convert_settled(
        self,
        line: tuple[list[Amount], list[Unit]],
        amounts: list[Amount],
        targets: list[Unit],
        request: Request | None,
    ) -> Output:
        for _, source in amounts:
            for target in targets:
                if source.category != target.category:
                    raise CalcError(
                        f"Can't convert {source.category} ({source.symbol}) to {target.category} ({target.symbol})"
                    )
        self._last_line = line
        digits = self._digits
        if len(amounts) == 1 and len(targets) == 1:
            (value, source), target = amounts[0], targets[0]
            return self._single(amounts, convert(value, source, target, digits), target, request)

        _check_same_kind([unit for _, unit in amounts] + targets, 'add or split')
        base = sum((unit.to_base(value, digits) for value, unit in amounts), Fraction(0))
        if len(targets) == 1:
            return self._single(amounts, targets[0].from_base(base, digits), targets[0], request)

        parts, exact = self._split(base, targets, request)
        self.last = (targets[-1].from_base(base, digits), targets[-1])  # exact, for "to cm" after it
        sign = '-' if base < 0 else ''
        approximate = '≈' if not exact else ''
        shown = sign + ' '.join(f'{part.text} {unit.symbol}' for part, unit in parts)
        coloured = ' '.join(f'{style.value(part.text)} {unit.symbol}' for part, unit in parts)
        return Output(f'{self._describe(amounts)} = {approximate}{sign}{coloured}', shown)

    def _split(
        self, base: Fraction, targets: list[Unit], request: Request | None
    ) -> tuple[list[tuple[Shown, Unit]], bool]:
        """`base` (in base units) as whole numbers of each target but the last, which gets the rest; and whether
        that's shown exactly (only a fraction is marked "≈" when it isn't, as for a single unit).

        The last part is rounded as it will be shown (to a fraction, the places setting or the precision), and when
        that rounds it up to a whole unit, the whole unit is carried: 71.999 in at places 2 is 6 ft 0 in, not
        5 ft 12 in, and 1.99999 h is 2 h 0 min, not 1 h 60 min."""
        digits = self._digits
        last = targets[-1]
        whole_parts, rest = _whole_parts(abs(base), targets, digits)
        shown_rest = rounded_for_display(rest / last.factor_for(digits), self.settings, request)
        exact = shown_rest * last.factor_for(digits) == rest
        if not exact:  # split again what's shown, which carries any whole unit the rounding made
            whole_parts, rest = _whole_parts(abs(base) - rest + shown_rest * last.factor_for(digits), targets, digits)
        parts: list[tuple[Shown, Unit]] = []
        for count, unit in whole_parts:
            if count or parts:  # leading zeros are left out: "5 in", not "0 ft 5 in"
                parts.append((Shown(self._format(Fraction(count))), unit))
        parts.append((self._show(rest / last.factor_for(digits), request), last))
        fraction = request is not None and request.kind == 'fraction'
        return parts, not (fraction and (not exact or parts[-1][0].approximate))

    def _overview(self, amounts: list[Amount], request: Request | None = None) -> Output:
        typed = amounts
        amounts, _, note = _settle_kinds(amounts, [])
        return _with_note(self._overview_settled(typed, amounts, request), note)

    def _overview_settled(self, typed: list[Amount], amounts: list[Amount], request: Request | None) -> Output:
        digits = self._digits
        source = amounts[0][1]
        value = source.from_base(sum((unit.to_base(v, digits) for v, unit in amounts), Fraction(0)), digits)
        given = {unit for _, unit in amounts} if len(amounts) > 1 else {source}
        common = [unit for unit in units_in(source.category) if unit.common]
        # every common unit was typed ("1 deg 1 rad 1 turn"): then the total is shown in all of them
        targets = [unit for unit in common if unit not in given] or common
        lines = [f'{self._describe(amounts)} is:']
        for unit in targets:
            converted = convert(value, source, unit, digits)
            lines.append(f'    {style.value(self._show(converted, request).display)} {unit.symbol}')
        self.last = (value, source)
        self._last_line = (typed, None)
        example = style.cmd(f'to {targets[-1].symbol}')
        reason = f'the last result is in several units (convert it to one, e.g. {example}, to copy it)'
        return Output('\n'.join(lines), uncopyable=reason)

    def _list_kinds(self, _argument: str) -> None:
        rows = []
        for category in CATEGORIES:
            units = units_in(category)
            examples = ', '.join(unit.symbol for unit in units if unit.common)
            rows.append([style.name(category), f'{len(units)} units', style.dim(f'e.g. {examples}')])
        print(style.heading('Kinds of unit'))
        print('\n'.join(style.table(rows)))
        one, everything = style.cmd('units <kind>'), style.cmd('units all')
        print(f'Enter {one} to see every unit of one kind, or {everything} for all of them')

    def _list_units(self, argument: str) -> None:
        wanted = argument.strip().lower()
        if not wanted:  # every unit of every kind is a couple of hundred lines: start with the overview
            self._list_kinds('')
            return
        categories = list(CATEGORIES) if wanted == 'all' else [c for c in CATEGORIES if c.startswith(wanted)]
        if not categories:
            raise CalcError(f'Unknown kind of unit "{argument}": choose {style.choices([*CATEGORIES, "all"])}')
        lines: list[str] = []
        for category in categories:
            if lines:
                lines.append('')
            lines.append(style.heading(f'{category.capitalize()} {style.dim("(base: " + BASE_UNITS[category] + ")")}'))
            rows = []
            for unit in units_in(category):
                others = [alias for alias in unit.aliases if normalize(alias) != normalize(unit.symbol)]
                rows.append([style.name(unit.symbol), unit.name, style.dim(', '.join(others))])
            lines += style.table(rows)
        print('\n'.join(lines))


def _converts_last(text: str, target: str) -> bool:
    """ "to cm" or "in cm" on its own converts the last result. ("in" is also the inch, so "in to cm" is 1 inch.)"""
    if text.split(maxsplit=1)[0].lower() != 'in':
        return True
    try:
        _parse_targets(target)
    except CalcError:
        return False
    return True


def _settle_kinds(amounts: list[Amount], targets: list[Unit]) -> tuple[list[Amount], list[Unit], str | None]:
    """The amounts and targets with units taken as the ones they also stand for where that's the only way to make
    them one kind ("16 oz to mL" is 16 fl oz), and a note saying so (None when nothing was taken for anything)."""
    swaps = settle_kinds([unit for _, unit in amounts] + targets)
    if not swaps:
        return amounts, targets, None
    amounts = [(value, swaps.get(unit, unit)) for value, unit in amounts]
    targets = sorted((swaps.get(unit, unit) for unit in targets), key=lambda unit: unit.factor, reverse=True)
    if len(set(targets)) < len(targets):  # "to fl oz oz"
        raise CalcError('Each unit can only appear once')
    taken = '; '.join(f'{old.symbol} is taken as {new.symbol}, the {_short_name(new)}' for old, new in swaps.items())
    return amounts, targets, f'({taken})'


def _short_name(unit: Unit) -> str:
    """A unit's name without what's in brackets: "pound-force"."""
    return unit.name.split(' (')[0]


def _with_note(output: Output, note: str | None) -> Output:
    return output if note is None else replace(output, text=f'{output.text}\n{style.dim(note)}')


def _whole_parts(magnitude: Fraction, targets: list[Unit], digits: int) -> tuple[list[tuple[int, Unit]], Fraction]:
    """`magnitude` (in base units) as a whole number of each target but the last, and what's left over."""
    rest = magnitude
    parts = []
    for unit in targets[:-1]:
        count = math.floor(rest / unit.factor_for(digits))
        rest -= count * unit.factor_for(digits)
        parts.append((count, unit))
    return parts, rest


def _unit(text: str) -> Unit:
    unit = find_unit(text)
    if unit is not None:
        return unit
    matches = case_matches(text)
    if len(matches) > 1:  # "mb": megabytes or megabits?
        listed = style.choices([f'{unit.symbol} ({unit.name.split(" (")[0]})' for unit in matches], quote=False)
        raise CalcError(f'"{text.strip()}" could be {listed}: type it with the capitals of the one you mean')
    if matches:
        raise CalcError(
            f'Unknown unit "{text.strip()}": short unit symbols are case-sensitive (Mm would be megametres),'
            f' so did you mean "{matches[0].symbol}"?'
        )
    names = [normalize(word) for unit in UNITS for word in (unit.symbol, *unit.aliases)]
    close = difflib.get_close_matches(normalize(text), names, n=3, cutoff=0.6)
    hint = f'did you mean {style.choices(close)}?' if close else 'enter "kinds" to see the kinds of unit'
    raise CalcError(f'Unknown unit "{text.strip()}": {hint}')


_LEXER_PAT: Final = re.compile(
    rf"""(?P<space>\s+)
    | (?P<to>(?:to|->)(?=\s|$))
    | (?P<number>{UNSIGNED_NUMBER})
    | (?P<quote>['"])
    | (?P<word>[^\s\d'"][^\s'"]*)
    | (?P<other>.)""",
    flags=re.IGNORECASE | re.VERBOSE,
)


def highlight_convert(text: str) -> Fragments:
    """Numbers, units it knows, and unknown units. A run of words that's one unit ("fl oz") is one unit, and the
    "in" that means "to" ("5 km in mi", but not the inch in "5 ft 9 in") is a keyword."""
    for m in _TO_PAT.finditer(text):
        if m.group().lower() != 'in':
            continue
        try:
            _parse_source(text[: m.start()], Fraction(1))
            _parse_targets(text[m.end() :])
        except CalcError:
            continue
        before, after = _highlight_pieces(text[: m.start()]), _highlight_pieces(text[m.end() :])
        return lexing.merge([*before, (lexing.KEYWORD, m.group()), *after])
    return _highlight_pieces(text)


def _highlight_pieces(text: str) -> Fragments:
    pieces = [(m.lastgroup or 'other', m.group()) for m in _LEXER_PAT.finditer(text)]
    fragments: Fragments = []
    index = 0
    while index < len(pieces):
        kind, piece = pieces[index]
        if kind != 'word':
            style_name = {'number': lexing.NUMBER, 'to': lexing.KEYWORD, 'quote': lexing.UNIT}.get(kind, '')
            fragments.append((style_name, piece))
            index += 1
            continue
        # the longest run of words (with the spaces between) that names a unit
        end = index + 1
        while end + 1 < len(pieces) and pieces[end][0] == 'space' and pieces[end + 1][0] == 'word':
            end += 2
        for stop in range(end, index, -1):
            run = ''.join(piece for _, piece in pieces[index:stop])
            if find_unit(run) is not None:
                fragments.append((lexing.UNIT, run))
                index = stop
                break
        else:
            known = piece.lower() in ('and',) or find_unit(piece) is not None
            fragments.append((lexing.UNIT if known else lexing.UNKNOWN, piece))
            index += 1
    return lexing.merge(fragments)
