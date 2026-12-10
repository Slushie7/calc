"""Units for convert mode.

Every factor is an exact definition, so conversions are done in exact rational arithmetic and
rounded only once, at the end:

    inch = 0.0254 m (international inch, 1959), so foot, yard and mile follow exactly
    pound = 0.45359237 kg (international avoirdupois pound, 1959)
    US gallon = 231 cubic inches; imperial gallon = 4.54609 L
    year = 365.2425 days (the Gregorian calendar's average); month = a twelfth of that
    standard gravity = 9.80665 m/s² (so pound-force = 0.45359237 * 9.80665 N, and horsepower follows)
    calorie = 4.184 J (thermochemical); BTU = 1055.05585262 J (International Table)
    electronvolt = 1.602176634E-19 J (exact since the 2019 SI); atmosphere = 101325 Pa
    mmHg = 133.322387415 Pa (conventional); torr = 1/760 atm
    acre = 4840 square yards; hectare = 10,000 m²
    kB, MB, GB, ... are powers of 1,000 bytes; KiB, MiB, GiB, ... powers of 1,024

The one factor that can't be exact is the radian, which is 180/π degrees: it uses π to 60 digits, or, at
a precision setting over 50 digits, π worked out to 10 digits more than the precision, so every digit
shown is right at any precision.

Temperatures are converted as temperatures, not differences: 0 °C is 32 °F.

A few names are used for a unit of another kind as well as their own: an ounce is also the fluid ounce
("16 oz to mL"), and the ounce, pound and kilogram are also their forces ("10 lb to N"). When the units of
a line can only be the same kind that way, they're taken as that (see settle_kinds).
"""

import functools
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from fractions import Fraction
from typing import Final, Literal

from ...constants import precise_constant

type Category = Literal[
    'length',
    'mass',
    'volume',
    'time',
    'speed',
    'temperature',
    'area',
    'energy',
    'power',
    'pressure',
    'data',
    'angle',
    'frequency',
    'force',
]
CATEGORIES: Final[tuple[Category, ...]] = (
    'length',
    'mass',
    'volume',
    'time',
    'speed',
    'temperature',
    'area',
    'energy',
    'power',
    'pressure',
    'data',
    'angle',
    'frequency',
    'force',
)

# the unit every other one in its category is defined against
BASE_UNITS: Final[dict[Category, str]] = {
    'length': 'm',
    'mass': 'kg',
    'volume': 'L',
    'time': 's',
    'speed': 'm/s',
    'temperature': 'K',
    'area': 'm²',
    'energy': 'J',
    'power': 'W',
    'pressure': 'Pa',
    'data': 'B',
    'angle': 'deg',
    'frequency': 'Hz',
    'force': 'N',
}


@dataclass(frozen=True)
class Unit:
    symbol: str  # how results show it
    name: str  # in words, for the units list
    category: Category
    factor: Fraction  # one of this unit in base units
    aliases: tuple[str, ...] = ()  # other ways to type it (matched without regard to case)
    offset: Fraction = Fraction(0)  # temperature only: base = (value + offset) * factor
    common: bool = False  # listed when a value is converted without naming a target
    # for a factor that can't be exact (the radian): the factor good to a number of significant digits
    precise: Callable[[int], Fraction] | None = None

    def factor_for(self, digits: int | None = None) -> Fraction:
        """The factor, good to at least `digits` significant digits (None: to any precision up to 50)."""
        if self.precise is not None and digits is not None and digits > _FACTOR_DIGITS:
            return self.precise(digits)
        return self.factor

    def to_base(self, value: Fraction, digits: int | None = None) -> Fraction:
        return (value + self.offset) * self.factor_for(digits)

    def from_base(self, value: Fraction, digits: int | None = None) -> Fraction:
        return value / self.factor_for(digits) - self.offset


def _f(text: str) -> Fraction:
    return Fraction(text)


_INCH: Final = _f('0.0254')
_FOOT: Final = _INCH * 12
_YARD: Final = _FOOT * 3
_MILE: Final = _YARD * 1760
_POUND: Final = _f('0.45359237')
_US_GALLON: Final = _INCH**3 * 231 * 1000  # in litres
_US_FLUID_OUNCE: Final = _US_GALLON / 128
_IMPERIAL_GALLON: Final = _f('4.54609')
_DAY: Final = Fraction(86400)
_YEAR: Final = _DAY * _f('365.2425')
_GRAVITY: Final = _f('9.80665')  # standard gravity, m/s²
_POUND_FORCE: Final = _POUND * _GRAVITY  # in newtons
_CALORIE: Final = _f('4.184')
_BTU: Final = _f('1055.05585262')
_MMHG: Final = _f('133.322387415')
_ATMOSPHERE: Final = Fraction(101325)
_PI: Final = _f('3.14159265358979323846264338327950288419716939937510582097494')
_FACTOR_DIGITS: Final = 50  # the precision _PI is good for, with 10 digits to spare


@functools.lru_cache(maxsize=4)
def _radian(digits: int) -> Fraction:
    """180/π, from π worked out to 10 digits more than `digits`."""
    return 180 / Fraction(precise_constant('pi', digits + 10))


def _unit(  # noqa: PLR0913 - a unit's definition, one table row each
    symbol: str,
    name: str,
    category: Category,
    factor: Fraction | int | str,
    *aliases: str,
    offset: Fraction | str = Fraction(0),
    common: bool = False,
    precise: Callable[[int], Fraction] | None = None,
) -> Unit:
    return Unit(symbol, name, category, Fraction(factor), aliases, Fraction(offset), common, precise)


UNITS: Final[tuple[Unit, ...]] = (
    # --- length (base: metre) ------------------------------------------------------------------
    _unit('m', 'metre', 'length', 1, 'meter', 'meters', 'metre', 'metres', common=True),
    _unit('km', 'kilometre', 'length', 1000, 'kilometer', 'kilometers', 'kilometre', 'kilometres', common=True),
    _unit('cm', 'centimetre', 'length', '0.01', 'centimeter', 'centimeters', 'centimetre', 'centimetres', common=True),
    _unit(
        'mm', 'millimetre', 'length', '0.001', 'millimeter', 'millimeters', 'millimetre', 'millimetres', common=True
    ),
    _unit('um', 'micrometre', 'length', '1e-6', 'µm', 'μm', 'micron', 'microns', 'micrometer', 'micrometers'),
    _unit('nm', 'nanometre', 'length', '1e-9', 'nanometer', 'nanometers', 'nanometre', 'nanometres'),
    _unit('in', 'inch', 'length', _INCH, 'inch', 'inches', '"', common=True),
    _unit('ft', 'foot', 'length', _FOOT, 'foot', 'feet', "'", common=True),
    _unit('yd', 'yard', 'length', _YARD, 'yard', 'yards', common=True),
    _unit('mi', 'mile', 'length', _MILE, 'mile', 'miles', common=True),
    _unit('nmi', 'nautical mile', 'length', 1852, 'nautical mile', 'nautical miles'),
    _unit('thou', 'thousandth of an inch', 'length', _INCH / 1000, 'mil', 'mils'),
    # --- mass (base: kilogram) -----------------------------------------------------------------
    _unit('kg', 'kilogram', 'mass', 1, 'kilogram', 'kilograms', 'kilo', 'kilos', common=True),
    _unit('g', 'gram', 'mass', '0.001', 'gram', 'grams', common=True),
    _unit('mg', 'milligram', 'mass', '1e-6', 'milligram', 'milligrams', common=True),
    _unit('mcg', 'microgram', 'mass', '1e-9', 'ug', 'µg', 'μg', 'microgram', 'micrograms'),
    _unit('t', 'tonne (metric ton)', 'mass', 1000, 'tonne', 'tonnes', 'metric ton', 'metric tons'),
    _unit('lb', 'pound', 'mass', _POUND, 'lbs', 'pound', 'pounds', common=True),
    _unit('oz', 'ounce', 'mass', _POUND / 16, 'ounce', 'ounces', common=True),
    _unit('st', 'stone', 'mass', _POUND * 14, 'stone', 'stones'),
    _unit('ton', 'US short ton', 'mass', _POUND * 2000, 'tons', 'short ton', 'short tons'),
    _unit('long ton', 'long (imperial) ton', 'mass', _POUND * 2240, 'long tons', 'imperial ton', 'imperial tons'),
    _unit('gr', 'grain', 'mass', _POUND / 7000, 'grain', 'grains'),
    _unit('ozt', 'troy ounce', 'mass', _f('0.0311034768'), 'troy ounce', 'troy ounces'),
    # --- volume (base: litre) ------------------------------------------------------------------
    _unit('L', 'litre', 'volume', 1, 'l', 'liter', 'liters', 'litre', 'litres', common=True),
    _unit(
        'mL',
        'millilitre',
        'volume',
        '0.001',
        'ml',
        'milliliter',
        'milliliters',
        'millilitre',
        'millilitres',
        common=True,
    ),
    _unit('uL', 'microlitre', 'volume', '1e-6', 'µl', 'μl', 'microliter', 'microliters', 'microlitre', 'microlitres'),
    _unit('cL', 'centilitre', 'volume', '0.01', 'centiliter', 'centiliters', 'centilitre', 'centilitres'),
    _unit('dL', 'decilitre', 'volume', '0.1', 'deciliter', 'deciliters', 'decilitre', 'decilitres'),
    _unit(
        'm3', 'cubic metre', 'volume', 1000, 'm^3', 'm³', 'cubic meter', 'cubic meters', 'cubic metre', 'cubic metres'
    ),
    _unit('cm3', 'cubic centimetre', 'volume', '0.001', 'cm^3', 'cm³', 'cc', 'cubic centimeter', 'cubic centimeters'),
    _unit('in3', 'cubic inch', 'volume', _INCH**3 * 1000, 'in^3', 'in³', 'cubic inch', 'cubic inches'),
    _unit('ft3', 'cubic foot', 'volume', _FOOT**3 * 1000, 'ft^3', 'ft³', 'cubic foot', 'cubic feet'),
    _unit(
        'gal', 'US gallon', 'volume', _US_GALLON, 'gallon', 'gallons', 'us gal', 'us gallon', 'us gallons', common=True
    ),
    _unit('qt', 'US quart', 'volume', _US_GALLON / 4, 'quart', 'quarts', common=True),
    _unit('pt', 'US pint', 'volume', _US_GALLON / 8, 'pint', 'pints'),
    _unit('cup', 'US cup', 'volume', _US_FLUID_OUNCE * 8, 'cups', common=True),
    _unit('fl oz', 'US fluid ounce', 'volume', _US_FLUID_OUNCE, 'floz', 'fluid ounce', 'fluid ounces', common=True),
    _unit('tbsp', 'tablespoon', 'volume', _US_FLUID_OUNCE / 2, 'tbs', 'tablespoon', 'tablespoons'),
    _unit('tsp', 'teaspoon', 'volume', _US_FLUID_OUNCE / 6, 'teaspoon', 'teaspoons'),
    _unit(
        'imp gal',
        'imperial gallon',
        'volume',
        _IMPERIAL_GALLON,
        'impgal',
        'uk gal',
        'imperial gallon',
        'imperial gallons',
    ),
    _unit(
        'imp pt', 'imperial pint', 'volume', _IMPERIAL_GALLON / 8, 'imppt', 'uk pt', 'imperial pint', 'imperial pints'
    ),
    _unit('imp fl oz', 'imperial fluid ounce', 'volume', _IMPERIAL_GALLON / 160, 'impfloz', 'uk fl oz'),
    # --- time (base: second) -------------------------------------------------------------------
    _unit('s', 'second', 'time', 1, 'sec', 'secs', 'second', 'seconds', common=True),
    _unit('ms', 'millisecond', 'time', '0.001', 'msec', 'millisecond', 'milliseconds', common=True),
    _unit('us', 'microsecond', 'time', '1e-6', 'µs', 'μs', 'microsecond', 'microseconds'),
    _unit('ns', 'nanosecond', 'time', '1e-9', 'nanosecond', 'nanoseconds'),
    _unit('min', 'minute', 'time', 60, 'mins', 'minute', 'minutes', common=True),
    _unit('h', 'hour', 'time', 3600, 'hr', 'hrs', 'hour', 'hours', common=True),
    _unit('d', 'day', 'time', _DAY, 'day', 'days', common=True),
    _unit('wk', 'week', 'time', _DAY * 7, 'week', 'weeks', common=True),
    _unit('mo', 'month (average)', 'time', _YEAR / 12, 'month', 'months'),
    _unit('yr', 'year (average Gregorian)', 'time', _YEAR, 'y', 'yrs', 'year', 'years', common=True),
    # --- speed (base: metre per second) --------------------------------------------------------
    _unit('m/s', 'metre per second', 'speed', 1, 'mps', 'meters per second', 'metres per second', common=True),
    _unit('km/h', 'kilometre per hour', 'speed', Fraction(1000, 3600), 'kph', 'kmh', 'kmph', common=True),
    _unit('mph', 'mile per hour', 'speed', _MILE / 3600, 'mi/h', 'miles per hour', common=True),
    _unit('ft/s', 'foot per second', 'speed', _FOOT, 'fps', 'feet per second', common=True),
    _unit('kn', 'knot', 'speed', Fraction(1852, 3600), 'kt', 'kts', 'knot', 'knots', common=True),
    # --- temperature (base: kelvin) ------------------------------------------------------------
    _unit('°C', 'degree Celsius', 'temperature', 1, 'c', 'celsius', 'centigrade', offset='273.15', common=True),
    _unit('°F', 'degree Fahrenheit', 'temperature', Fraction(5, 9), 'f', 'fahrenheit', offset='459.67', common=True),
    _unit('K', 'kelvin', 'temperature', 1, 'k', 'kelvin', 'kelvins', common=True),
    _unit('°R', 'degree Rankine', 'temperature', Fraction(5, 9), 'r', 'rankine'),
    # --- area (base: square metre) -------------------------------------------------------------
    _unit(
        'm²',
        'square metre',
        'area',
        1,
        'm2',
        'm^2',
        'sq m',
        'square meter',
        'square meters',
        'square metre',
        'square metres',
        common=True,
    ),
    _unit(
        'cm²',
        'square centimetre',
        'area',
        '1e-4',
        'cm2',
        'cm^2',
        'sq cm',
        'square centimeter',
        'square centimeters',
        'square centimetre',
        'square centimetres',
        common=True,
    ),
    _unit(
        'mm²',
        'square millimetre',
        'area',
        '1e-6',
        'mm2',
        'mm^2',
        'sq mm',
        'square millimeter',
        'square millimeters',
        'square millimetre',
        'square millimetres',
    ),
    _unit(
        'km²',
        'square kilometre',
        'area',
        '1e6',
        'km2',
        'km^2',
        'sq km',
        'square kilometer',
        'square kilometers',
        'square kilometre',
        'square kilometres',
        common=True,
    ),
    _unit('ha', 'hectare', 'area', 10_000, 'hectare', 'hectares', common=True),
    _unit(
        'in²',
        'square inch',
        'area',
        _INCH**2,
        'in2',
        'in^2',
        'sq in',
        'sqin',
        'square inch',
        'square inches',
        common=True,
    ),
    _unit(
        'ft²',
        'square foot',
        'area',
        _FOOT**2,
        'ft2',
        'ft^2',
        'sq ft',
        'sqft',
        'square foot',
        'square feet',
        common=True,
    ),
    _unit('yd²', 'square yard', 'area', _YARD**2, 'yd2', 'yd^2', 'sq yd', 'sqyd', 'square yard', 'square yards'),
    _unit(
        'mi²',
        'square mile',
        'area',
        _MILE**2,
        'mi2',
        'mi^2',
        'sq mi',
        'sqmi',
        'square mile',
        'square miles',
        common=True,
    ),
    _unit('acre', 'acre', 'area', _YARD**2 * 4840, 'acres', 'ac', common=True),
    # --- energy (base: joule) ------------------------------------------------------------------
    _unit('J', 'joule', 'energy', 1, 'joule', 'joules', common=True),
    _unit('kJ', 'kilojoule', 'energy', 1000, 'kilojoule', 'kilojoules', common=True),
    _unit('MJ', 'megajoule', 'energy', 10**6, 'megajoule', 'megajoules'),
    _unit('Wh', 'watt-hour', 'energy', 3600, 'watt-hour', 'watt-hours', 'watt hour', 'watt hours'),
    _unit(
        'kWh',
        'kilowatt-hour',
        'energy',
        3_600_000,
        'kilowatt-hour',
        'kilowatt-hours',
        'kilowatt hour',
        'kilowatt hours',
        common=True,
    ),
    _unit('MWh', 'megawatt-hour', 'energy', 3_600_000_000, 'megawatt-hour', 'megawatt-hours'),
    _unit('cal', 'calorie (small)', 'energy', _CALORIE, 'calorie', 'calories'),
    _unit(
        'kcal',
        'kilocalorie (food Calorie)',
        'energy',
        _CALORIE * 1000,
        'Cal',
        'kilocalorie',
        'kilocalories',
        'food calorie',
        'food calories',
        common=True,
    ),
    _unit('BTU', 'British thermal unit', 'energy', _BTU, 'btu', 'btus', common=True),
    _unit(
        'eV',
        'electronvolt',
        'energy',
        '1.602176634e-19',
        'electronvolt',
        'electronvolts',
        'electron volt',
        'electron volts',
    ),
    # --- power (base: watt) --------------------------------------------------------------------
    _unit('mW', 'milliwatt', 'power', '0.001', 'milliwatt', 'milliwatts'),
    _unit('W', 'watt', 'power', 1, 'watt', 'watts', common=True),
    _unit('kW', 'kilowatt', 'power', 1000, 'kilowatt', 'kilowatts', common=True),
    _unit('MW', 'megawatt', 'power', 10**6, 'megawatt', 'megawatts'),
    _unit('hp', 'horsepower (550 ft·lbf/s)', 'power', _FOOT * _POUND_FORCE * 550, 'horsepower', 'bhp', common=True),
    _unit('metric hp', 'metric horsepower (75 kgf·m/s)', 'power', _GRAVITY * 75, 'PS', 'metric horsepower', 'cv'),
    _unit('BTU/h', 'BTU per hour', 'power', _BTU / 3600, 'btu/h', 'btu/hr', 'btuh'),
    # --- pressure (base: pascal) ---------------------------------------------------------------
    _unit('Pa', 'pascal', 'pressure', 1, 'pascal', 'pascals'),
    _unit('kPa', 'kilopascal', 'pressure', 1000, 'kilopascal', 'kilopascals', common=True),
    _unit('MPa', 'megapascal', 'pressure', 10**6, 'megapascal', 'megapascals'),
    _unit('bar', 'bar', 'pressure', 100_000, 'bars', common=True),
    _unit('mbar', 'millibar', 'pressure', 100, 'millibar', 'millibars', 'hPa'),
    _unit('psi', 'pound per square inch', 'pressure', _POUND_FORCE / _INCH**2, 'lbf/in2', 'lbf/in²', common=True),
    _unit('atm', 'standard atmosphere', 'pressure', _ATMOSPHERE, 'atmosphere', 'atmospheres', common=True),
    _unit('mmHg', 'millimetre of mercury', 'pressure', _MMHG, 'mm hg', 'millimeters of mercury'),
    _unit('inHg', 'inch of mercury', 'pressure', _MMHG * _f('25.4'), 'in hg', 'inches of mercury', common=True),
    _unit('torr', 'torr', 'pressure', _ATMOSPHERE / 760, 'torrs'),
    # --- data size (base: byte) ----------------------------------------------------------------
    _unit('bit', 'bit', 'data', Fraction(1, 8), 'bits', 'b'),
    _unit('kbit', 'kilobit (1,000 bits)', 'data', Fraction(1000, 8), 'Kb', 'kilobit', 'kilobits'),
    _unit('Mbit', 'megabit (10⁶ bits)', 'data', Fraction(10**6, 8), 'Mb', 'megabit', 'megabits'),
    _unit('Gbit', 'gigabit (10⁹ bits)', 'data', Fraction(10**9, 8), 'Gb', 'gigabit', 'gigabits'),
    _unit('B', 'byte', 'data', 1, 'byte', 'bytes', common=True),
    _unit('kB', 'kilobyte (1,000 bytes)', 'data', 1000, 'KB', 'kilobyte', 'kilobytes', common=True),
    _unit('MB', 'megabyte (10⁶ bytes)', 'data', 10**6, 'megabyte', 'megabytes', common=True),
    _unit('GB', 'gigabyte (10⁹ bytes)', 'data', 10**9, 'gigabyte', 'gigabytes', common=True),
    _unit('TB', 'terabyte (10¹² bytes)', 'data', 10**12, 'terabyte', 'terabytes'),
    _unit('PB', 'petabyte (10¹⁵ bytes)', 'data', 10**15, 'petabyte', 'petabytes'),
    _unit('KiB', 'kibibyte (1,024 bytes)', 'data', 2**10, 'kibibyte', 'kibibytes', common=True),
    _unit('MiB', 'mebibyte (1,024² bytes)', 'data', 2**20, 'mebibyte', 'mebibytes', common=True),
    _unit('GiB', 'gibibyte (1,024³ bytes)', 'data', 2**30, 'gibibyte', 'gibibytes', common=True),
    _unit('TiB', 'tebibyte (1,024⁴ bytes)', 'data', 2**40, 'tebibyte', 'tebibytes'),
    _unit('PiB', 'pebibyte (1,024⁵ bytes)', 'data', 2**50, 'pebibyte', 'pebibytes'),
    # --- angle (base: degree) ------------------------------------------------------------------
    _unit('deg', 'degree', 'angle', 1, '°', 'degree', 'degrees', common=True),
    _unit('rad', 'radian', 'angle', 180 / _PI, 'radian', 'radians', common=True, precise=_radian),
    _unit('grad', 'gradian', 'angle', Fraction(9, 10), 'gradian', 'gradians', 'gon'),
    _unit('turn', 'turn (revolution)', 'angle', 360, 'turns', 'rev', 'revs', 'revolution', 'revolutions', common=True),
    _unit('arcmin', 'minute of arc', 'angle', Fraction(1, 60), 'arcminute', 'arcminutes'),
    _unit('arcsec', 'second of arc', 'angle', Fraction(1, 3600), 'arcsecond', 'arcseconds'),
    # --- frequency (base: hertz) ---------------------------------------------------------------
    _unit('Hz', 'hertz', 'frequency', 1, 'hertz', common=True),
    _unit('kHz', 'kilohertz', 'frequency', 1000, 'kilohertz', common=True),
    _unit('MHz', 'megahertz', 'frequency', 10**6, 'megahertz', common=True),
    _unit('GHz', 'gigahertz', 'frequency', 10**9, 'gigahertz'),
    _unit(
        'rpm', 'revolution per minute', 'frequency', Fraction(1, 60), 'rev/min', 'revolutions per minute', common=True
    ),
    # --- force (base: newton) ------------------------------------------------------------------
    _unit('N', 'newton', 'force', 1, 'newton', 'newtons', common=True),
    _unit('kN', 'kilonewton', 'force', 1000, 'kilonewton', 'kilonewtons'),
    _unit('lbf', 'pound-force', 'force', _POUND_FORCE, 'pound-force', 'pounds-force', 'pound force', common=True),
    _unit(
        'kgf', 'kilogram-force', 'force', _GRAVITY, 'kilogram-force', 'kilograms-force', 'kilopond', 'kp', common=True
    ),
    _unit('ozf', 'ounce-force', 'force', _POUND_FORCE / 16, 'ounce-force', 'ounces-force'),
    _unit('dyn', 'dyne', 'force', '1e-5', 'dyne', 'dynes'),
)


def clean(text: str) -> str:
    """A unit name as typed, tidied but keeping its case: no degree sign, trailing dot or extra spaces.
    (A degree sign on its own is kept: it's degrees of angle, as in "90°".)"""
    if text.strip() in ('°', 'º'):
        return '°'
    text = text.replace('°', '').replace('º', '').strip().rstrip('.')
    return ' '.join(text.split())


def normalize(text: str) -> str:
    """A unit name tidied and lowercased, for case-insensitive matching."""
    return clean(text).lower()


_EXACT: Final[dict[str, Unit]] = {}  # every name, in its own case
_FOLDED: Final[dict[str, list[Unit]]] = {}  # every name, lowercased: more than one unit where case matters
for _unit_entry in UNITS:
    for _word in (_unit_entry.symbol, *_unit_entry.aliases):
        _key = clean(_word)
        if _key in _EXACT and _EXACT[_key] is not _unit_entry:
            raise ValueError(f'Unit name "{_word}" is used twice')
        _EXACT[_key] = _unit_entry
        _folded = _FOLDED.setdefault(_key.lower(), [])
        if _unit_entry not in _folded:
            _folded.append(_unit_entry)


def find_unit(text: str) -> Unit | None:
    """The unit called `text`, or None.

    Symbols are case-sensitive, as SI symbols are (Mm is megametres, not millimetres), so a short
    mixed-case name has to match exactly. Text in one case ("KM", "km"), or longer than 3 letters
    ("Feet"), is also matched without regard to case, unless that would fit more than one unit
    ("mb": MB or Mb): then it's None, and case_matches() names them.
    """
    key = clean(text)
    if key in _EXACT:
        return _EXACT[key]
    if key.islower() or key.isupper() or len(key) > 3:
        found = _FOLDED.get(key.lower(), [])
        return found[0] if len(found) == 1 else None
    return None


# The units a name can also stand for, one per kind: the US fluid ounce (the default, as the US gallon and pint are)
# and the forces. Only these are ever taken for another unit, and never the other way round: "fl oz to g" is an
# error, since "fl oz" can't mean anything but volume.
_STAND_IN_SYMBOLS: Final[dict[str, tuple[str, ...]]] = {
    'oz': ('fl oz', 'ozf'),
    'lb': ('lbf',),
    'kg': ('kgf',),
}
STAND_INS: Final[dict[Unit, dict[Category, Unit]]] = {}
for _symbol, _others in _STAND_IN_SYMBOLS.items():
    _stand_ins = STAND_INS[_EXACT[_symbol]] = {}
    for _other in _others:
        _stand_in = _EXACT[_other]
        if _stand_in.category == _EXACT[_symbol].category or _stand_in.category in _stand_ins:
            raise ValueError(f'{_symbol} can stand for one unit of each other kind, and {_other} is a second')
        _stand_ins[_stand_in.category] = _stand_in


def settle_kinds(units: Iterable[Unit]) -> dict[Unit, Unit] | None:
    """How to make `units` all one kind by taking some of them as the units they also stand for (STAND_INS):
    each unit to replace and its replacement. {} when they're already one kind, and None when they can't be
    made one, or could be made more than one (then nothing is guessed).

    [oz, mL] -> {oz: fl oz}; [lb, oz, N] -> {lb: lbf, oz: ozf}; [oz, lb] -> {}; [fl oz, g] -> None."""
    units = list(units)
    if len({unit.category for unit in units}) <= 1:
        return {}
    fits = [
        category
        for category in CATEGORIES
        if all(unit.category == category or category in STAND_INS.get(unit, {}) for unit in units)
    ]
    if len(fits) != 1:
        return None
    return {unit: STAND_INS[unit][fits[0]] for unit in units if unit.category != fits[0]}


def stand_in_kinds(unit: Unit) -> list[Category]:
    """The other kinds `unit` can be taken as (volume and force for oz), for completion."""
    return list(STAND_INS.get(unit, {}))


def case_matches(text: str) -> list[Unit]:
    """The units `text` could be if case didn't matter (for the error saying which), or []."""
    return list(_FOLDED.get(normalize(text), []))


def units_in(category: Category) -> list[Unit]:
    return [unit for unit in UNITS if unit.category == category]


def convert(value: Fraction, source: Unit, target: Unit, digits: int | None = None) -> Fraction:
    """`value` in `source` units, in `target` units. digits: the precision it will be shown at."""
    if source.category != target.category:
        raise ValueError(f"can't convert {source.category} to {target.category}")
    return target.from_base(source.to_base(value, digits), digits)
