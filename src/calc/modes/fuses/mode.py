"""Fuses mode: estimates a circuit's current from the voltage drop measured across its fuse."""

import copy
import re
from dataclasses import replace
from decimal import Decimal
from typing import ClassVar, Final

from ... import lexing, style
from ...completion import Suggestion, matching
from ...display import Request, show_number
from ...errors import CalcError
from ...lexing import Fragments
from ...settings import Settings
from ...style import strip_ansi
from ..base import Mode, Output
from .data import FAMILIES, FUSE_TYPES, Fuse, FuseFamily, estimate_current, find_family

_NUMBER: Final = r'(\d+(?:\.\d*)?|\.\d+)'
# "<amps> <millivolts>", each with an optional unit: "10 5", "10a 5mv", "7.5 A 12.3 mV"; or the drop in volts,
# "10 0.005v"
_READING_PAT: Final = re.compile(rf'{_NUMBER}(?:\s*a\s*|\s+){_NUMBER}\s*(mv|v)?', flags=re.ASCII)

_INPUT_FORMAT: Final = '[fuse-type] <amp-rating> <millivolts-dropped>'

# Real fuses drop a few percent to tens of percent more or less than the datasheet's typical figure, so a drop
# up to this much over the rated one is "about the rated current" rather than an overload
TOLERANCE: Final = 0.10


def _parse_reading(reading: str) -> re.Match[str]:
    """An "<amps> <millivolts>" reading, with the amps and millivolts as groups 1 and 2."""
    m = _READING_PAT.fullmatch(reading)
    if m is not None:
        return m
    if re.search(r'(?:^|\s)-', reading):
        raise CalcError("The amp rating and the millivolts dropped can't be negative")
    raise CalcError(f'Expected {_INPUT_FORMAT}, e.g. "mini 10 5"')


def amps(rating: float) -> str:
    return f'{rating:g} A'


def chip(rating: float, fuse: Fuse) -> str:
    """The amp rating drawn in the fuse's own colours."""
    return fuse.colored(f' {amps(rating)} ')


def format_current(current: float, settings: Settings | None = None, request: Request | None = None) -> str:
    """A current in A, or mA below 1 A: one decimal, unless the places setting or a request says otherwise, and
    with commas when they're on. A current that would show as 1000.0 mA is shown as 1.0 A.

    It's an estimate either way (the result says "roughly"), so a fraction isn't marked "≈" as well."""
    if current < 1:
        text = _amount_text(current * 1000, settings, request)
        if request is not None or Decimal(text.replace(',', '').split()[0].split('/')[0] or '0') < 1000:
            return f'{text} mA'
    return f'{_amount_text(current, settings, request)} A'


def _amount_text(amount: float, settings: Settings | None, request: Request | None) -> str:
    if settings is None:
        return f'{amount:.1f}'
    if settings.places is None and request is None:
        settings = replace(settings, places=1, places_fixed=True)  # one decimal, through the usual display
    return show_number(Decimal(repr(amount)), settings, request=request, use_format=False, mixed=True).text


class FusesMode(Mode):
    name: ClassVar[str] = 'fuses'
    title: ClassVar[str] = 'Fuse Current Calculator'
    summary: ClassVar[str] = 'estimates the current through a fuse from the voltage drop across it'

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self.family: FuseFamily | None = None
        self._last_reading: str | None = None  # the last reading worked out, for "as fraction" on its own

    @property
    def fuse_type(self) -> str | None:
        return self.family.name if self.family else None

    @property
    def prompt(self) -> str:
        return f'fuses:{self.fuse_type} >>> ' if self.family else 'fuses >>> '

    def status(self) -> list[str]:
        if self.family:
            lines = [f'Fuse type is currently {style.value(self.family.name)} ({self.family.title})']
        else:
            lines = [f'Choose a fuse type by entering its name: {style.choices(FUSE_TYPES)}']
        lines.append(f'Enter {style.cmd(_INPUT_FORMAT)}')
        return lines

    def help_lines(self) -> list[str]:
        lines = self.help_intro()
        for _, section in self.help_sections().values():
            lines += ['', *section]
        return lines

    def help_intro(self) -> list[str]:
        c, d = style.cmd, style.dim
        return [
            style.heading('Fuses mode'),
            'Estimates the current flowing through a circuit from the voltage drop measured across its fuse,',
            "using the manufacturers' typical figures for each fuse. Treat the result as a good estimate: real",
            'fuses vary from the typical figures, and measuring across the blades adds contact resistance.',
            '',
            f'Enter {c(_INPUT_FORMAT)}; the units ("A" and "mV", or "V") are optional.',
            'If the fuse type is left out, the last one entered is used. A fuse type on its own selects it and',
            'lists its ratings.',
            *style.table(
                [
                    [c('mini'), d('select MINI fuses and list their ratings')],
                    [c('mini 10 5'), d('a 10 A MINI fuse dropping 5 mV')],
                    [c('7.5a 12mv'), d('a 7.5 A fuse of the selected type dropping 12 mV')],
                    [c('10 0.005v'), d('the drop in volts')],
                ]
            ),
        ]

    def help_sections(self) -> dict[str, tuple[str, list[str]]]:
        d = style.dim
        model = [
            style.heading('How the estimate works'),
            "At a small current a fuse's resistance is its cold resistance; at its rated current it has warmed up,",
            "and its resistance is the datasheet's voltage drop divided by the rating. In between, the resistance",
            'is modelled as rising with the heat the fuse dissipates, so the estimate matches both datasheet figures.',
            f'A drop up to {TOLERANCE:.0%} over the typical one at the rating is "about the rated current", since'
            ' real fuses vary',
            'that much. Above that the fuse is overloaded and the model no longer holds, so a range is shown:',
            'from the rating up to the current the hot resistance alone would give.',
        ]
        rows = []
        for family in FAMILIES:
            aliases = f' {d("(also " + style.choices(family.aliases) + ")")}' if family.aliases else ''
            rows.append([style.cmd(family.name), f'{family.title}{aliases}'])
            rows.append(['', d(f'figures: {family.source}')])
        types = [style.heading('Fuse types'), *style.table(rows)]
        return {
            'model': ('how the estimate is worked out', model),
            'types': ('the fuse types, and where their figures come from', types),
        }

    def suggestions(self, text: str, explicit: bool) -> list[Suggestion]:
        words = text.lower().split()
        trailing_space = text[-1:].isspace()
        if not words or (len(words) == 1 and not trailing_space):
            word = words[0] if words else ''
            if word[:1].isdigit() and self.family is not None:  # a rating of the selected type: "10"
                return matching(word, _ratings(self.family))
            if not explicit and not words:
                return []
            return matching(word, ((family.name, family.title) for family in FAMILIES))
        family = find_family(words[0])
        if family is not None and (len(words) == 1 or (len(words) == 2 and not trailing_space)):
            word = '' if trailing_space else words[1]
            return matching(word, _ratings(family))
        return []

    def redisplay(self, request: Request) -> Output | None:
        if self._last_reading is None:
            raise CalcError(f'There is no result to show {request}')
        return self.evaluate(self._last_reading, request)

    def preview(self, text: str, request: Request | None = None) -> str | None:
        """Only the current a reading gives: not "Fuse type is now ...", which isn't so until it's entered."""
        clone = copy.copy(self)
        output = (
            clone.redisplay(request) if request is not None and not text.strip() else clone.evaluate(text, request)
        )
        readings = (
            [line for line in strip_ansi(output.text).splitlines() if line.startswith('Current')] if output else []
        )
        return readings[0] if readings else None

    def snapshot(self) -> object:
        return (self.family, self._last_reading)

    def restore(self, state: object) -> None:
        assert isinstance(state, tuple)
        self.family, self._last_reading = state

    def evaluate(self, text: str, request: Request | None = None) -> Output | None:  # noqa: PLR0912
        words = text.strip().lower().split(maxsplit=1)
        if not words:
            return None
        lines: list[str] = []

        if words[0][0].isalpha():
            family = find_family(words[0])
            if family is None:
                raise CalcError(f'Unknown fuse type "{words[0]}": choose {style.choices(FUSE_TYPES)}')
            if family is not self.family:
                self.family = family
                lines.append(f'Fuse type is now {style.value(family.name)} ({family.title})')
            if len(words) == 1:
                lines.append(self._ratings_line(family))
                return Output('\n'.join(lines))
            reading = words[1]
        else:
            reading = text.strip().lower()

        if self.family is None:
            raise CalcError(f'Choose a fuse type first by entering its name: {style.choices(FUSE_TYPES)}')
        family = self.family

        m = _parse_reading(reading)
        rating, millivolts = float(m.group(1)), float(m.group(2))
        if m.group(3) == 'v':  # the drop in volts: "0.005v"
            millivolts *= 1000

        fuse = family.ratings.get(rating)
        if fuse is None:
            ratings = style.choices([amps(rating) for rating in family.ratings], quote=False)
            raise CalcError(f'There is no {amps(rating)} {family.name} fuse: they come in {ratings}')

        self._last_reading = f'{family.name} {m.group(1)} {m.group(2)}{m.group(3) or ""}'

        def current_text(current: float) -> str:
            return format_current(current, self.settings, request)

        described = f'Current drawn by a {chip(rating, fuse)} {family.name} fuse dropping {millivolts:g} mV'
        if fuse.drop_mv is not None and fuse.drop_mv < millivolts <= fuse.drop_mv * (1 + TOLERANCE):
            # within the spread of real fuses around the typical drop: the rated current, give or take
            shown = current_text(rating)
            lines.append(f'{described} is about {style.value(shown)}, its rating')
            lines.append(
                style.dim(
                    f'(the typical drop at {amps(rating)} is {fuse.drop_mv:g} mV, and real fuses vary from it by a few'
                    f' percent or more, so {millivolts:g} mV is within what the rated current gives)'
                )
            )
            return Output('\n'.join(lines), shown, value=rating)
        if fuse.drop_mv is not None and millivolts > fuse.drop_mv:
            # Past its rating the fuse keeps heating up, beyond what the model covers (its estimate
            # levels off at 1.3 to 4 times the rating). Resistance only rises with current, so the
            # current lies between the rating and what the hot resistance alone would give.
            low, high = current_text(rating), current_text(millivolts / fuse.drop_mv * rating)
            lines.append(f'{described} is between {style.value(low)} and {style.value(high)}')
            lines.append(
                style.problem(
                    f"(that's more than the fuse's {amps(rating)} rating, where the heating model no longer holds,"
                    ' so only a range can be given)'
                )
            )
            return Output('\n'.join(lines), f'{low} to {high}')

        current = estimate_current(fuse, rating, millivolts)
        shown = current_text(current)
        value = current  # (the number carried to calc mode)
        lines.append(f'{described} is roughly {style.value(shown)}')
        if fuse.drop_mv is None and current > rating / 4:
            # with no published drop, the resistance is taken as constant; really it rises as the fuse heats
            note = '(no voltage drop is published for this fuse, so its heating is not accounted for:'
            lines.append(style.dim(f'{note} the real current is probably lower)'))
            if current > rating:
                lines.append(style.problem(f"(that's more than the fuse's {amps(rating)} rating)"))
        return Output('\n'.join(lines), shown, value=value)

    def highlight(self, text: str) -> Fragments:
        fragments: Fragments = []
        # a word starts with a letter and runs on through digits and hyphens: "micro2", "lp-mini"
        for m in re.finditer(r'\s+|\d+(?:\.\d*)?|\.\d+|[a-z][a-z0-9-]*|.', text, flags=re.IGNORECASE):
            piece = m.group()
            if piece[0].isdigit() or (piece[0] == '.' and len(piece) > 1):
                fragments.append((lexing.NUMBER, piece))
            elif piece.lower() in ('a', 'mv', 'v'):
                fragments.append((lexing.UNIT, piece))
            elif piece[0].isalpha():
                fragments.append((lexing.KEYWORD if find_family(piece) else lexing.UNKNOWN, piece))
            else:
                fragments.append(('', piece))
        return lexing.merge(fragments)

    def status_items(self) -> list[str]:
        return [f'{self.family.name} fuses'] if self.family else []

    @staticmethod
    def _ratings_line(family: FuseFamily) -> str:
        chips = ' '.join(chip(rating, fuse) for rating, fuse in family.ratings.items())
        return f'Amp ratings for {family.name} fuses: {chips}'


def _ratings(family: FuseFamily) -> list[tuple[str, str]]:
    """A fuse type's ratings, for the completion menu: (rating, colour)."""
    return [(f'{rating:g}', f'{fuse.color or "glass"}') for rating, fuse in family.ratings.items()]
