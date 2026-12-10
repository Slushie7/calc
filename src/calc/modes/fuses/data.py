"""Fuse data and the current estimate.

Every figure is a manufacturer's *typical* value from its datasheet:

    cold resistance   measured at a small current (Bussmann: at most 10% of the rating), with the
                      fuse at room temperature
    voltage drop      measured at the rated current, once the fuse has warmed up

Sources (checked November 2026):
    blade and JCASE fuses   Littelfuse Automotive Passenger Car Catalog: MICRO2 (0327), MICRO3
                            (0337), Low Profile MINI 58V (0891), MINI 32V (0297), ATOF 32V (0287),
                            MAXI 32V (0299), JCASE 32V (0495), Low Profile JCASE 58V (0895)
    glass fuses             Eaton Bussmann AGC datasheet (fast-acting 1/4" x 1-1/4" glass tube)
    housing colours         ISO 8820 colour code as used by Littelfuse and Bussmann; MAXI 25 A is
                            grey and 35 A brown (not the blade fuses' clear and blue-green)

The chart this replaced (Power Probe's) turned out to be the reciprocal of these same cold
resistances for blade and glass fuses, but its JCASE figures matched no Littelfuse data, and
its 80 A and 100 A JCASE ratings aren't Littelfuse parts, so they're gone.

Individual fuses vary from the typical figures (a few percent to tens of percent, and between
brands), and contact resistance adds to the drop if you measure across the blades rather than
the test points, so the result is an estimate.
"""

import math
from dataclasses import dataclass, field
from typing import Final, Literal

from colorama import Back, Fore, Style

FuseColor = Literal[
    '',
    'black',
    'blue',
    'blue-green',
    'brown',
    'clear',
    'green',
    'grey',
    'orange',
    'pink',
    'red',
    'tan',
    'violet',
    'yellow',
]

# FuseColor -> (foreground, background) colorama codes
_COLOR_CODES: Final[dict[FuseColor, tuple[str, str]]] = {
    '': (Fore.RESET, Back.RESET),
    'black': (Fore.WHITE, Back.BLACK),
    'blue': (Fore.WHITE, Back.BLUE),
    'blue-green': (Fore.BLACK, Back.CYAN),
    'brown': (Fore.BLACK, Back.YELLOW),
    'clear': (Fore.BLACK, Back.LIGHTWHITE_EX),
    'green': (Fore.BLACK, Back.GREEN),
    'grey': (Fore.WHITE, Back.LIGHTBLACK_EX),
    'orange': (Fore.BLACK, Back.LIGHTRED_EX),
    'pink': (Fore.WHITE, Back.LIGHTMAGENTA_EX),
    'red': (Fore.WHITE, Back.RED),
    'tan': (Fore.BLACK, Back.WHITE),
    'violet': (Fore.WHITE, Back.MAGENTA),
    'yellow': (Fore.BLACK, Back.LIGHTYELLOW_EX),
}


@dataclass(frozen=True)
class Fuse:
    color: FuseColor
    cold_mohm: float  # typical cold resistance, milliohms
    drop_mv: float | None  # typical voltage drop at the rated current, millivolts (None: not published)

    def colored(self, text: object) -> str:
        """`text` in this fuse's colours (plain for colourless glass fuses)."""
        fg, bg = _COLOR_CODES[self.color]
        return f'{fg}{bg}{text}{Style.RESET_ALL}'


@dataclass(frozen=True)
class FuseFamily:
    name: str  # what you type
    title: str  # what it is
    source: str  # where its figures come from
    ratings: dict[float, Fuse]  # amp rating -> fuse
    aliases: tuple[str, ...] = field(default=())


# ISO 8820 colours for blade fuses (MICRO2, MICRO3, MINI, Low Profile MINI, ATO)
_BLADE_COLORS: Final[dict[float, FuseColor]] = {
    1: 'black',
    2: 'grey',
    3: 'violet',
    4: 'pink',
    5: 'tan',
    7.5: 'brown',
    10: 'red',
    15: 'blue',
    20: 'yellow',
    25: 'clear',
    30: 'green',
    35: 'blue-green',
    40: 'orange',
}
_MAXI_COLORS: Final[dict[float, FuseColor]] = {
    20: 'yellow',
    25: 'grey',
    30: 'green',
    35: 'brown',
    40: 'orange',
    50: 'red',
    60: 'blue',
    70: 'tan',
    80: 'clear',
}
_JCASE_COLORS: Final[dict[float, FuseColor]] = {
    20: 'blue',
    25: 'clear',  # "white" / natural
    30: 'pink',
    40: 'green',
    50: 'red',
    60: 'yellow',
}


def _table(colors: dict[float, FuseColor], rows: dict[float, tuple[float, float | None]]) -> dict[float, Fuse]:
    """rows: amp rating -> (cold resistance in mΩ, voltage drop in mV)."""
    return {rating: Fuse(colors.get(rating, ''), cold, drop) for rating, (cold, drop) in rows.items()}


FAMILIES: Final[tuple[FuseFamily, ...]] = (
    FuseFamily(
        'standard',
        'ATO / ATC / ATOF standard blade',
        'Littelfuse ATOF 32V (0287)',
        _table(
            _BLADE_COLORS,
            {
                1: (123, 176),
                2: (53.5, 141),
                3: (31.1, 137),
                4: (22.8, 136),
                5: (17.85, 128),
                7.5: (10.91, 116),
                10: (7.70, 109),
                15: (4.80, 102),
                20: (3.38, 98),
                25: (2.52, 92),
                30: (1.97, 84),
                35: (1.61, 87),
                40: (1.44, 96),
            },
        ),
        aliases=('ato', 'atc', 'atof', 'regular'),
    ),
    FuseFamily(
        'mini',
        'MINI / ATM blade',
        'Littelfuse MINI 32V (0297)',
        _table(
            _BLADE_COLORS,
            {
                2: (55.60, 171),
                3: (33.75, 153),
                4: (23.48, 121),
                5: (17.75, 129),
                7.5: (10.85, 135),
                10: (7.42, 108),
                15: (4.58, 98),
                20: (3.21, 96),
                25: (2.36, 86),
                30: (1.85, 87),
            },
        ),
        aliases=('atm',),
    ),
    FuseFamily(
        'lpmini',
        'Low Profile MINI blade',
        'Littelfuse Low Profile MINI 58V (0891)',
        _table(
            _BLADE_COLORS,
            {
                2: (54.2, 151),
                5: (17.21, 114),
                7.5: (10.65, 105),
                10: (7.59, 97),
                15: (4.70, 75),
                20: (3.35, 99),
                25: (2.56, 96),
                30: (2.06, 96),
            },
        ),
        aliases=('lp-mini', 'lowprofilemini'),
    ),
    FuseFamily(
        'micro2',
        'MICRO2 blade (two terminals)',
        'Littelfuse MICRO2 32V (0327)',
        _table(
            _BLADE_COLORS,
            {
                3: (31.7, 113),
                5: (17.4, 116),
                7.5: (10.8, 106),
                10: (7.7, 102),
                15: (4.9, 94),
                20: (3.5, 91),
                25: (2.6, 90),
                30: (2.1, 88),
            },
        ),
        aliases=('micro',),
    ),
    FuseFamily(
        'micro3',
        'MICRO3 blade (three terminals; figures per circuit)',
        'Littelfuse MICRO3 32V (0337)',
        _table(
            _BLADE_COLORS,
            {
                3: (31.7, 113),
                5: (17.4, 116),
                7.5: (10.8, 106),
                10: (7.8, 102),
                15: (4.9, 94),
            },
        ),
    ),
    FuseFamily(
        'maxi',
        'MAXI / APX blade',
        'Littelfuse MAXI 32V (0299)',
        _table(
            _MAXI_COLORS,
            {
                20: (3.10, 76),
                25: (2.39, 75),
                30: (1.95, 77),
                35: (1.71, 75),
                40: (1.42, 75),
                50: (1.10, 73),
                60: (0.89, 77),
                70: (0.64, 61),
                80: (0.54, 62),
            },
        ),
        aliases=('apx',),
    ),
    FuseFamily(
        'jcase',
        'JCASE cartridge',
        'Littelfuse JCASE 32V (0495)',
        _table(
            _JCASE_COLORS,
            {
                20: (4.29, 106),
                25: (3.28, 101),
                30: (2.12, 91),
                40: (1.30, 87),
                50: (0.99, 88),
                60: (0.76, 87),
            },
        ),
        aliases=('cartridge',),
    ),
    FuseFamily(
        'lpjcase',
        'Low Profile JCASE cartridge',
        'Littelfuse Low Profile JCASE 58V (0895)',
        _table(
            _JCASE_COLORS,
            {
                20: (4.48, 104),
                25: (3.39, 113),
                30: (2.68, 107),
                40: (1.89, 102),
                50: (1.08, 96),
                60: (0.83, 96),
            },
        ),
        aliases=('lp-jcase',),
    ),
    FuseFamily(
        'glass',
        'AGC fast-acting glass tube',
        'Bussmann AGC (several 10-30 A figures are published to only 1 significant digit)',
        # Bussmann publishes the voltage drop in volts; converted to mV here. The 40 A fuse's cold
        # resistance really is listed as higher than the 35 A fuse's.
        _table(
            {},
            {
                1: (190, 310),
                1.25: (145, 350),
                1.5: (115, 270),
                2: (78, 280),
                2.25: (67, 260),
                2.5: (57, 310),
                3: (45, 250),
                4: (30, 220),
                5: (24, 230),
                6: (20, 230),
                7: (17, 230),
                7.5: (14.6, None),
                8: (14, 190),
                9: (12, 180),
                10: (8, 200),
                12: (7.0, None),
                14: (6.2, None),
                15: (6, 140),
                20: (4, 120),
                25: (3, 110),
                30: (2, 120),
                35: (1.4, None),
                40: (1.9, None),
            },
        ),
        aliases=('agc',),
    ),
)

FUSE_TYPES: Final[tuple[str, ...]] = tuple(family.name for family in FAMILIES)
_BY_NAME: Final[dict[str, FuseFamily]] = {
    word: family for family in FAMILIES for word in (family.name, *family.aliases)
}


def find_family(word: str) -> FuseFamily | None:
    return _BY_NAME.get(word.lower())


# ------------------------------------------------------------------------------------------------
# The estimate
# ------------------------------------------------------------------------------------------------


def heating_coefficient(fuse: Fuse, rating: float) -> float:
    """k in R(I) = R_cold / (1 - k*I**2), chosen so that the model gives the datasheet's voltage drop
    at the rated current. 0 when no voltage drop is published (resistance treated as constant).

    The model: the element's resistance rises in proportion to its temperature rise, which is in
    proportion to the power dissipated in it, I**2 * R. Solving R = R_cold * (1 + a * I**2 * R) for R
    gives the form above. It is exact at both ends of the range the datasheet covers (a small
    current, and the rated current) and a reasonable first-order estimate in between.
    """
    if fuse.drop_mv is None:
        return 0.0
    cold = fuse.cold_mohm / 1000
    hot = fuse.drop_mv / 1000 / rating
    return max(0.0, 1 - cold / hot) / rating**2


def estimate_current(fuse: Fuse, rating: float, millivolts: float) -> float:
    """The current in amps that drops `millivolts` across this fuse.

    Solves V = I * R_cold / (1 - k*I**2) for I, written in the form that stays accurate when k or V
    is tiny: I = 2V / (R_cold + sqrt(R_cold**2 + 4kV**2)).
    """
    volts = millivolts / 1000
    cold = fuse.cold_mohm / 1000
    k = heating_coefficient(fuse, rating)
    return 2 * volts / (cold + math.sqrt(cold * cold + 4 * k * volts * volts))
