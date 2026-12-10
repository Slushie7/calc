"""Settings shared by every mode.

A setting is two things: a field on `Settings` that holds its value, and an entry in SETTINGS that
describes the command which shows and changes it. The app turns every entry into a command that
works in every mode, and both the "settings" list and "help" are generated from the same entries,
so they can't drift out of date. To add a setting:

    1. add a field to Settings
    2. add a Setting to SETTINGS (the factories below cover on/off, choice and number settings)
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Final, Literal, get_args

from . import style
from .errors import CalcError

type DisplayFormat = Literal['default', 'bin', 'hex', 'eng']
type SuffixMode = Literal['metric', 'financial']

DISPLAY_FORMATS: Final[tuple[DisplayFormat, ...]] = get_args(DisplayFormat.__value__)
SUFFIX_MODES: Final[tuple[SuffixMode, ...]] = get_args(SuffixMode.__value__)

DEFAULT_PRECISION: Final = 28
MAX_PRECISION: Final = 100_000  # pi takes about 3 s and e about 1 s at this many digits

# Headings that settings are listed under. A mode names its group in Mode.settings_group.
GENERAL: Final = 'General'
CALC: Final = 'Calc mode'
TIME: Final = 'Time mode'

MAX_PLACES: Final = 100
# The most digits a result can be zero-padded to ("format hex 8", "as bin 64"): a register is at most a few
# hundred bits, and a padded line of millions of characters takes minutes to print to a Windows console.
MAX_PAD: Final = 1024
WIDTHS: Final = (8, 16, 32, 64)
DEFAULT_UNDO: Final = 50
MAX_UNDO: Final = 1000


@dataclass
class Settings:
    clipboard: bool = True  # copy every result to the clipboard
    debug: bool = False  # full tracebacks instead of one-line error messages
    commas: bool = False  # commas group digits, in what you type and in results
    decimal: bool = True  # Decimal arithmetic; False means plain ints and floats
    precision: int = DEFAULT_PRECISION  # significant digits for Decimal arithmetic
    display_format: DisplayFormat = 'default'
    pad: int = 0  # zero-pad results to at least this many digits
    suffixes: SuffixMode = 'metric'
    places: int | None = None  # round shown numbers to this many decimals (display only); None: as many as there are
    places_fixed: bool = False  # with places: always show exactly that many decimals, padding with zeros
    width: int | None = None  # show negative numbers in hex and binary as a register this many bits wide
    undo: int = DEFAULT_UNDO  # undo steps kept in each mode; 0 turns undo off
    preview: bool = True  # show what the line would give while typing
    twenty_four: bool = False  # times of day on a 24-hour clock (time mode)
    autosave: bool = False  # keep calc mode's variables between sessions
    sum_stats: bool = False  # in sum mode, show the entries' count, mean, min and max


type Getter = Callable[[Settings], str]
type Changer = Callable[[Settings, str], None]


@dataclass(frozen=True)
class Setting:
    names: tuple[str, ...]  # command words; the first one is the setting's name
    label: str  # how messages refer to it: "<label> is now <value>"
    usage: str  # argument syntax for help, e.g. "on|off"
    summary: str  # one line for help and the settings list
    group: str  # heading it is listed under
    show: Getter  # the current value, compact: "on", "28", "hex 8"
    change: Changer  # parses an argument and applies it; raises CalcError if it's invalid
    describe: Getter | None = None  # the current value for messages, when that should be wordier than `show`
    options: tuple[tuple[str, str], ...] = ()  # (value, description) pairs offered by tab completion
    fields: tuple[str, ...] = ()  # the Settings fields it controls (default: the one named like the setting)

    @property
    def name(self) -> str:
        return self.names[0]

    def describe_value(self, settings: Settings) -> str:
        return (self.describe or self.show)(settings)

    def reset(self, settings: Settings) -> None:
        """Put the setting back to its default ("places reset")."""
        defaults = Settings()
        for field in self.fields or (self.name,):
            setattr(settings, field, getattr(defaults, field))


# --------------------------------------------------------------------------------------------
# Argument parsing
# --------------------------------------------------------------------------------------------

_TRUE_WORDS: Final = frozenset({'on', 'true', 'yes', 'enable', 'enabled', '1'})
_FALSE_WORDS: Final = frozenset({'off', 'false', 'no', 'disable', 'disabled', '0'})


def parse_toggle(argument: str) -> bool:
    word = argument.strip().lower()
    if word in _TRUE_WORDS:
        return True
    if word in _FALSE_WORDS:
        return False
    raise CalcError(f'Expected "on" or "off", not "{argument}"')


def parse_int(argument: str, what: str) -> int:
    try:
        return int(argument.strip().replace(',', ''))
    except ValueError:
        raise CalcError(f'"{argument}" is not a valid {what}') from None


def pick[Choice: str](argument: str, options: tuple[Choice, ...], what: str) -> Choice:
    word = argument.strip().lower()
    for option in options:
        if option == word:
            return option
    raise CalcError(f'Unknown {what} "{argument}": choose {style.choices(options)}')


# --------------------------------------------------------------------------------------------
# The settings
# --------------------------------------------------------------------------------------------


def _toggle(attr: str, label: str, summary: str, group: str, *, name: str | None = None) -> Setting:
    """An on/off setting for the field `attr`, with the command `name` (default: the field's name)."""
    name = name or attr

    def show(settings: Settings) -> str:
        return 'on' if getattr(settings, attr) else 'off'

    def describe(settings: Settings) -> str:
        return 'enabled' if getattr(settings, attr) else 'disabled'

    def change(settings: Settings, argument: str) -> None:
        setattr(settings, attr, parse_toggle(argument))

    options = (('on', f'turn {name} on'), ('off', f'turn {name} off'))
    fields = (attr,) if name != attr else ()
    return Setting((name,), label, 'on|off', summary, group, show, change, describe, options, fields)


def _change_precision(settings: Settings, argument: str) -> None:
    digits = parse_int(argument, 'number of digits')
    if not 1 <= digits <= MAX_PRECISION:
        raise CalcError(f'Precision must be between 1 and {MAX_PRECISION:,}')
    settings.precision = digits


def _show_format(settings: Settings) -> str:
    return f'{settings.display_format} {settings.pad}' if settings.pad else settings.display_format


def _describe_format(settings: Settings) -> str:
    if settings.pad:
        return f'{settings.display_format}, zero-padded to {settings.pad} digits'
    return settings.display_format


def _change_format(settings: Settings, argument: str) -> None:
    words = argument.split()
    if not words:
        raise CalcError(f'Expected a display format: choose {style.choices(DISPLAY_FORMATS)}')
    if len(words) > 2:
        raise CalcError('Expected a format and an optional number of digits, e.g. "format bin 8"')
    display_format = pick(words[0], DISPLAY_FORMATS, 'display format')
    pad = parse_int(words[1], 'number of digits') if len(words) == 2 else 0
    if pad < 0:
        raise CalcError('The number of digits to pad to cannot be negative')
    if pad > MAX_PAD:
        raise CalcError(f'Results can be zero-padded to at most {MAX_PAD:,} digits')
    if pad and display_format == 'eng':
        raise CalcError('Zero-padding isn\'t available with "eng"')
    settings.display_format = display_format
    settings.pad = pad


def _change_suffixes(settings: Settings, argument: str) -> None:
    settings.suffixes = pick(argument, SUFFIX_MODES, 'suffix set')


def _off_or_int(argument: str, what: str) -> int | None:
    if argument.strip().lower() in ('off', 'none', 'default'):
        return None
    return parse_int(argument, what)


def _change_places(settings: Settings, argument: str) -> None:
    """ "places 2", "places 2 fixed" or "places fixed 2" (padded with zeros: 3.00), "places off"."""
    words = argument.lower().split()
    fixed = 'fixed' in words
    rest = [word for word in words if word != 'fixed']
    if len(rest) != 1 or words.count('fixed') > 1:
        raise CalcError(
            'Expected a number of decimal places, optionally with "fixed" (e.g. "places 2 fixed"), or "off"'
        )
    places = _off_or_int(rest[0], 'number of decimal places')
    if places is None and fixed:
        raise CalcError('"fixed" needs a number of decimal places, e.g. "places 2 fixed"')
    if places is not None and not 0 <= places <= MAX_PLACES:
        raise CalcError(f'Places must be between 0 and {MAX_PLACES}, or "off"')
    settings.places, settings.places_fixed = places, fixed


def show_places(settings: Settings) -> str:
    if settings.places is None:
        return 'off'
    return f'{settings.places} fixed' if settings.places_fixed else str(settings.places)


def _describe_places(settings: Settings) -> str:
    if settings.places is None:
        return 'off'
    decimals = f'{settings.places} {"decimal" if settings.places == 1 else "decimals"}'
    return f'exactly {decimals} (padded with zeros)' if settings.places_fixed else f'at most {decimals}'


def _change_width(settings: Settings, argument: str) -> None:
    width = _off_or_int(argument, 'register width')
    if width is not None and width not in WIDTHS:
        raise CalcError(f'The width must be {style.choices([str(w) for w in WIDTHS], "or")} bits, or "off"')
    settings.width = width


def _change_undo(settings: Settings, argument: str) -> None:
    steps = parse_int(argument, 'number of undo steps')
    if not 0 <= steps <= MAX_UNDO:
        raise CalcError(f'Undo steps must be between 0 (off) and {MAX_UNDO:,}')
    settings.undo = steps


def _change_clock(settings: Settings, argument: str) -> None:
    word = argument.strip().lower().removesuffix('h').removesuffix('-hour').removesuffix(' hour')
    if word not in ('12', '24'):
        raise CalcError('Expected "12" or "24"')
    settings.twenty_four = word == '24'


SETTINGS: Final[tuple[Setting, ...]] = (
    _toggle('clipboard', 'Automatic clipboard copying', 'copy every result to the clipboard', GENERAL),
    _toggle('debug', 'Debug mode', 'show a full traceback when an error occurs', GENERAL),
    _toggle(
        'autosave',
        'Autosave',
        "keep calc mode's variables between sessions (saved as they change, and loaded at the start)",
        CALC,
    ),
    _toggle('commas', 'Comma grouping', 'commas group digits, both in what you type and in results', CALC),
    _toggle('decimal', 'Decimal arithmetic', 'exact Decimal arithmetic; "off" uses plain ints and floats', CALC),
    Setting(
        names=('prec', 'precision'),
        label='Precision',
        usage='<digits>',
        summary=f'significant digits for Decimal arithmetic (1 to {MAX_PRECISION:,}; default {DEFAULT_PRECISION})',
        group=CALC,
        show=lambda settings: str(settings.precision),
        change=_change_precision,
        describe=lambda settings: f'{settings.precision:,} significant digits',
        fields=('precision',),
    ),
    Setting(
        names=('format',),
        label='Display format',
        usage=f'{"|".join(DISPLAY_FORMATS)} [digits]',
        summary='show results in decimal, binary, hex or engineering form (4.7k), optionally zero-padded',
        group=CALC,
        show=_show_format,
        change=_change_format,
        describe=_describe_format,
        fields=('display_format', 'pad'),
        options=(
            ('default', 'plain decimal'),
            ('bin', 'binary: 0b101101 (whole numbers)'),
            ('hex', 'hexadecimal: 0x2D (whole numbers)'),
            ('eng', 'engineering, with SI prefixes: 4.7k, 220n'),
        ),
    ),
    Setting(
        names=('suffix', 'suffixes'),
        label='Suffix set',
        usage='|'.join(SUFFIX_MODES),
        summary='which letters after a number scale it, e.g. "5k" (see "help" in calc mode)',
        group=CALC,
        show=lambda settings: settings.suffixes,
        change=_change_suffixes,
        fields=('suffixes',),
        options=(('metric', 'm is milli, M is mega: k M G T m u n p ...'), ('financial', 'm is million: k m b')),
    ),
    Setting(
        names=('places',),
        label='Decimal places',
        usage='<digits> [fixed]|off',
        summary='round shown numbers to this many decimals ("fixed": always that many, 3.00); only the display',
        group=GENERAL,
        show=show_places,
        change=_change_places,
        describe=_describe_places,
        options=(
            ('off', 'as many decimals as the result has'),
            ('2', 'at most two decimals: 3, 3.5, 3.14'),
            ('2 fixed', 'exactly two decimals: 3.00, 3.50, 3.14'),
        ),
        fields=('places', 'places_fixed'),
    ),
    Setting(
        names=('width',),
        label='Register width',
        usage='8|16|32|64|off',
        summary='show negative numbers in hex and binary as a register of this many bits holds them',
        group=GENERAL,
        show=lambda settings: 'off' if settings.width is None else str(settings.width),
        change=_change_width,
        describe=lambda settings: 'off' if settings.width is None else f'{settings.width} bits',
        options=(('off', 'negative numbers as -0x...'), *((str(w), f"{w}-bit two's complement") for w in WIDTHS)),
    ),
    Setting(
        names=('undolimit', 'undo-limit'),
        label='Undo limit',
        usage='<steps>',
        summary=f'how many lines "undo" can step back, in each mode (0 turns it off; default {DEFAULT_UNDO})',
        group=GENERAL,
        show=lambda settings: str(settings.undo),
        change=_change_undo,
        fields=('undo',),
    ),
    _toggle('preview', 'Live preview', 'show what the line would give while you type', GENERAL),
    _toggle(
        'sum_stats',
        'Sum stats',
        'in sum mode, show the count, mean, min and max of the entries (also "sum stats on|off")',
        GENERAL,
        name='sumstats',
    ),
    Setting(
        names=('clock',),
        label='Clock',
        usage='12|24',
        summary='show times of day on a 12-hour (3:15pm) or 24-hour (15:15) clock',
        group=TIME,
        show=lambda settings: '24' if settings.twenty_four else '12',
        change=_change_clock,
        fields=('twenty_four',),
        describe=lambda settings: '24-hour' if settings.twenty_four else '12-hour',
        options=(('12', '3:15pm'), ('24', '15:15')),
    ),
)


def find_setting(word: str) -> Setting | None:
    for setting in SETTINGS:
        if word in setting.names:
            return setting
    return None


SUM_STATS: Final = next(setting for setting in SETTINGS if setting.name == 'sumstats')


def run_setting_command(setting: Setting, settings: Settings, argument: str) -> bool:
    """What a setting's command does: show the setting (no argument), change it, or put it back to its default
    ("reset"), printing what happened. True when it was changed, and so needs saving."""
    if not argument.strip():
        print(f'{setting.label} is currently {style.value(setting.describe_value(settings))}')
        return False
    resetting = argument.strip().lower() == 'reset'
    if resetting:
        setting.reset(settings)
    else:
        setting.change(settings, argument)
    note = ' ' + style.dim('(the default)') if resetting else ''
    print(f'{setting.label} is now {style.value(setting.describe_value(settings))}{note}')
    return True
