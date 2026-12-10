"""The one-off "as eng", "as sci" and "as %" formats."""

from decimal import Decimal

import pytest
from helpers import run

from calc.app import App
from calc.display import Request, scientific, split_request
from calc.errors import CalcError


def first(out: str) -> str:
    return out.strip().splitlines()[0]


@pytest.mark.parametrize(
    ('text', 'request_'),
    [
        ('4700 as eng', Request('eng')),
        ('4700 in engineering', Request('eng')),
        ('4700 as sci', Request('sci')),
        ('4700 AS Scientific', Request('sci')),
        ('0.125 as %', Request('percent')),
        ('0.125 in percent', Request('percent')),
        ('as %', Request('percent')),
        ('1 as decimal', Request('dec')),  # longer words win: not "dec" followed by "imal"
    ],
)
def test_reading_the_new_requests(text: str, request_: Request) -> None:
    assert split_request(text)[1] == request_


@pytest.mark.parametrize('text', ['5 as eng 3', '5 as sci 2', '5 as % 2'])
def test_only_fraction_hex_and_bin_take_a_number(text: str) -> None:
    with pytest.raises(CalcError, match='takes no number after it'):
        split_request(text)


def test_request_text() -> None:
    assert str(Request('percent')) == 'as %'
    assert str(Request('eng')) == 'as eng'


@pytest.mark.parametrize(
    ('line', 'expected'),
    [
        ('4700 * 1.5 as eng', '7.05k'),
        ('1/4.7k as eng', '212.7659574468085106382978723u'),
        ('0 as eng', '0'),
        ('-0.00022 as sci', '-2.2E-4'),
        ('123456 as sci', '1.23456E+5'),
        ('1 as sci', '1E+0'),
        ('0 as sci', '0E+0'),
        ('0.125 as %', '12.5%'),
        ('-1234.5 in %', '-123450%'),
        ('1 as %', '100%'),
        ('255 as hex 8', '0x000000FF'),  # (already there: hex and bin take a number to pad to)
        ('5 as bin 8', '0b00000101'),
    ],
)
def test_new_formats(app: App, capsys: pytest.CaptureFixture[str], line: str, expected: str) -> None:
    assert first(run(app, capsys, line)) == expected


def test_new_formats_on_their_own_show_the_last_result(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, '1/8')
    assert first(run(app, capsys, 'as %')) == '12.5%'
    assert first(run(app, capsys, 'as eng')) == '125m'
    assert first(run(app, capsys, 'as sci')) == '1.25E-1'


def test_places_applies(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'places 2')
    assert first(run(app, capsys, '1/3 as sci')) == '3.33E-1'
    assert first(run(app, capsys, '9.999 as sci')) == '1E+1'  # rounds up into the next power
    assert first(run(app, capsys, '2/3 as %')) == '66.67%'
    run(app, capsys, 'places 2 fixed')
    assert first(run(app, capsys, '0.5 as %')) == '50.00%'


def test_floats_go_through_their_shortest_decimal(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'decimal off')
    assert first(run(app, capsys, '0.07 as %')) == '7%'  # not 7.000000000000001%
    assert first(run(app, capsys, '0.1 as sci')) == '1E-1'


def test_eng_beyond_the_prefixes_is_shown_plainly(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    out = run(app, capsys, '10**30 as eng')
    assert first(out) == '1E+30'
    assert 'No SI prefix goes that far' in out


def test_the_copy_is_as_shown(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, '0.125 as %')
    assert app.mode.last_copy == '12.5%'


def test_in_other_modes(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'convert')
    assert first(run(app, capsys, '1 mi to km as sci')) == '1 mi = 1.609344E+0 km'
    assert first(run(app, capsys, '4700 m to mm as eng')) == '4700 m = 4.7M mm'
    run(app, capsys, 'time')
    out = run(app, capsys, '9am to 5pm as %')
    assert 'Only numbers can be shown as %, not a duration' in out


def test_scientific() -> None:
    assert scientific(Decimal('4700'), 28) == '4.7E+3'
    assert scientific(Decimal('9.996'), 28, places=2) == '1E+1'
    assert scientific(Decimal('9.996'), 28, places=2, fixed=True) == '1.00E+1'
    assert scientific(Decimal('-0.5'), 28) == '-5E-1'
