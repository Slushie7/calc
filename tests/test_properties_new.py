"""Property tests for 2.4 (#69): nine properties checked on random inputs.

Needs hypothesis (pip install hypothesis); skipped without it.
"""

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

import pytest

pytest.importorskip('hypothesis')

from hypothesis import given, settings, strategies

from calc.display import Request, show_number
from calc.modes.convert.units import CATEGORIES, convert, units_in
from calc.modes.time.context import Context
from calc.modes.time.engine import TimeEngine
from calc.modes.time.operations import Operations, _add_workdays
from calc.modes.time.values import DAY, Clock, Date, Duration, add_months, calendar_difference, hms
from calc.settings import Settings

NOW = dt.datetime(2026, 11, 26, 14, 40, 12)
DATES = strategies.dates(min_value=dt.date(1900, 1, 1), max_value=dt.date(2100, 12, 31))
EXAMPLES = settings(max_examples=200, deadline=None)


def engine() -> TimeEngine:
    return TimeEngine(Settings(), lambda: NOW)


def value_of(text: str) -> object:
    result = engine().evaluate(text)
    assert result is not None
    return result.value


def us_date(date: dt.date) -> str:
    return f'{date.month}/{date.day}/{date.year}'


@EXAMPLES
@given(DATES, strategies.integers(0, 20_000))
def test_a_date_plus_and_minus_n_days_is_the_same_date(date: dt.date, days: int) -> None:
    assert value_of(f'{us_date(date)} + {days} days - {days} days') == Date(date)


@EXAMPLES
@given(strategies.integers(0, DAY - 1), strategies.integers(0, 500 * 3600))
def test_a_time_plus_and_minus_a_duration_is_the_same_time(start: int, seconds: int) -> None:
    hour, rest = divmod(start, 3600)
    clock = f'{hour % 12 or 12}:{rest // 60:02}:{rest % 60:02}{"am" if hour < 12 else "pm"}'
    duration = hms(Fraction(seconds), always_seconds=True)  # h:mm:ss can only be a duration
    assert value_of(f'{clock} + {duration} - {duration}') == Clock(Fraction(start))


@EXAMPLES
@given(strategies.integers(0, 24 * 60 - 1), strategies.integers(0, 24 * 60 - 1))
def test_a_range_is_b_minus_a_past_midnight(a: int, b: int) -> None:
    def clock(minutes: int) -> str:
        hour, minute = divmod(minutes, 60)
        return f'{hour % 12 or 12}:{minute:02}{"am" if hour < 12 else "pm"}'

    value = value_of(f'{clock(a)} to {clock(b)}')
    assert isinstance(value, Duration)
    assert value.seconds == ((b - a) % (24 * 60)) * 60


@EXAMPLES
@given(DATES, DATES)
def test_a_difference_in_years_months_and_days_adds_back(first: dt.date, second: dt.date) -> None:
    start, end = sorted((first, second))
    years, months, days = calendar_difference(start, end)
    assert 0 <= months < 12 and days >= 0
    assert add_months(start, years * 12 + months)[0] + dt.timedelta(days=days) == end


@EXAMPLES
@given(DATES.filter(lambda date: date.weekday() < 5), strategies.integers(0, 2_000))
def test_adding_workdays_and_counting_them_back(start: dt.date, count: int) -> None:
    end = _add_workdays(start, count)
    ops = Operations(Context(NOW))
    span = (dt.datetime.combine(start, dt.time()), dt.datetime.combine(end, dt.time()))
    counted = ops.count_workdays(Duration(Fraction((end - start).days * DAY), in_days=True, span=span))
    assert counted.value == count


@EXAMPLES
@given(strategies.integers(-1000 * 3600, 1000 * 3600))
def test_an_h_mm_display_reads_back_as_the_same_duration(seconds: int) -> None:
    text = hms(Fraction(seconds))
    value = value_of(text)
    assert isinstance(value, Duration)
    assert value.seconds == seconds


@EXAMPLES
@given(
    strategies.sampled_from(CATEGORIES).flatmap(
        lambda category: strategies.tuples(
            strategies.sampled_from(units_in(category)), strategies.sampled_from(units_in(category))
        )
    ),
    strategies.fractions(min_value=-(10**12), max_value=10**12, max_denominator=10**6),
)
def test_converting_there_and_back_is_exact(units: tuple[object, object], value: Fraction) -> None:
    source, target = units
    assert convert(convert(value, source, target), target, source) == value  # type: ignore[arg-type]


@EXAMPLES
@given(
    strategies.decimals(min_value=-(10**9), max_value=10**9, places=6, allow_nan=False, allow_infinity=False),
    strategies.integers(0, 5),
    strategies.booleans(),
)
def test_places_rounds_half_up(value: Decimal, places: int, fixed: bool) -> None:
    expected = value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    if expected.is_zero():
        expected = abs(expected)  # "0.00", never "-0.00"
    text = format(expected, 'f')
    if not fixed and '.' in text:
        text = text.rstrip('0').removesuffix('.')  # "3.50" -> "3.5", "3.00" -> "3"
    assert show_number(value, Settings(places=places, places_fixed=fixed)).text == text
    assert Decimal(text) == expected  # trimming never changes the value shown


@EXAMPLES
@given(
    strategies.fractions(min_value=-1000, max_value=1000, max_denominator=10**9),
    strategies.integers(1, 1024),
    strategies.booleans(),
)
def test_as_fraction_n_is_within_half_of_one_nth(value: Fraction, denominator: int, mixed: bool) -> None:
    shown = show_number(value, Settings(), request=Request('fraction', denominator), mixed=mixed).text
    sign = -1 if shown.startswith('-') else 1
    parts = shown.lstrip('-').split()
    parsed = sum((Fraction(part) for part in parts), Fraction(0)) * sign
    assert abs(parsed - value) <= Fraction(1, 2 * denominator)
