"""Calc mode's 2.4 additions: factorial (#10), the bit helpers (#20), and variables (#21)."""

import json
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest
from helpers import run, value_of

from calc.app import App
from calc.errors import CalcError
from calc.modes.calc import CalcMode
from calc.modes.calc.engine import Evaluator
from calc.modes.calc.mode import BIT_HELPERS
from calc.modes.calc.saves import SaveStore, Unsaveable, decode, encode
from calc.settings import Settings

D = Decimal


@pytest.fixture
def saving(app: App, tmp_path: Path) -> Path:
    """Saved variables go to a temporary folder."""
    mode = app.modes['calc']
    assert isinstance(mode, CalcMode)
    mode.saves = SaveStore(tmp_path / 'vars')
    return tmp_path / 'vars'


def lines(out: str) -> list[str]:
    return [line for line in out.splitlines() if line]


# ----------------------------------------------------------------------------------------------
# Factorial (#10)
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('source', 'expected'),
    [
        ('5!', D(120)),
        ('0!', D(1)),
        ('3!!', D(720)),  # (3!)!
        ('2**3!', D(64)),  # binds tighter than **
        ('-3!', D(-6)),  # -(3!)
        ('(1+2)!', D(6)),
        ('[1, 2, 4][2]!', D(24)),
        ('factorial(3)!', D(720)),
        ('5! / 3!', D(20)),
        ('5!=3', True),  # still "not equal"
        ('5! == 120', True),
        ('5 != 5', False),
    ],
)
def test_factorial(engine: Evaluator, source: str, expected: object) -> None:
    assert value_of(engine, source) == expected


def test_factorial_of_a_name_and_in_a_lambda(engine: Evaluator) -> None:
    engine.evaluate('n = 4')
    assert value_of(engine, 'n!') == 24
    engine.evaluate('f = lambda k: k! + 1')
    assert value_of(engine, 'f(4)') == 25


def test_factorial_leaves_fstring_conversions_alone(engine: Evaluator) -> None:
    engine.evaluate('x = 4')
    assert value_of(engine, "f'{x!r}'") == "Decimal('4')"
    assert value_of(engine, "f'{x!s}'") == '4'


@pytest.mark.parametrize(
    ('source', 'message'),
    [
        ('2.5!', "Factorial (!) needs a whole number that isn't negative, not 2.5"),
        ('(-1)!', "Factorial (!) needs a whole number that isn't negative, not -1"),
        ('100000!', 'more than 100,000 digits'),  # refused rather than hanging
    ],
)
def test_factorial_errors(engine: Evaluator, source: str, message: str) -> None:
    with pytest.raises(CalcError, match=message.replace('(', r'\(').replace(')', r'\)')):
        engine.evaluate(source)


def test_factorial_with_decimal_off() -> None:
    engine = Evaluator(Settings(decimal=False))
    assert value_of(engine, '5!') == 120
    assert value_of(engine, '5.0!') == 120


@pytest.mark.parametrize('source', ['!5', '5 ! 3', 'x!2'])
def test_exclamation_marks_that_arent_factorials(engine: Evaluator, source: str) -> None:
    engine.evaluate('x = 1')
    with pytest.raises(SyntaxError):
        engine.evaluate(source)


# ----------------------------------------------------------------------------------------------
# Bits and bytes (#20)
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(('call', 'result', 'does'), BIT_HELPERS)
def test_bit_helper_help_examples(
    app: App, capsys: pytest.CaptureFixture[str], call: str, result: str, does: str
) -> None:
    del does
    assert lines(run(app, capsys, call)) == [result]


@pytest.mark.parametrize(
    ('source', 'expected'),
    [
        ('bit(0)', D(1)),
        ('bit(64)', D(2**64)),
        ('bits(0)', []),
        ('bits(1)', [D(0)]),
        ('bits(bit(100))', [D(100)]),
        ('field(0xA5, 0, 0)', D(1)),
        ('field(0xA5, 0, 3)', D(5)),
        ('field(0xFF, 4, 100)', D(15)),
        ('setfield(0, 0, 7, 255)', D(255)),
        ('setfield(0xFFFF, 4, 7, 0)', D(0xFF0F)),
        ('bswap32(0x12345678)', D(0x78563412)),
        ('bswap64(0x0102030405060708)', D(0x0807060504030201)),
        ('bswap16(bswap16(0xBEEF))', D(0xBEEF)),
        ('signed(0x7F, 8)', D(127)),
        ('signed(0x80, 8)', D(-128)),
        ('signed(-1, 8)', D(-1)),
        ('unsigned(-1, 64)', D(2**64 - 1)),
        ('signed(unsigned(-12345, 32), 32)', D(-12345)),  # a round trip
    ],
)
def test_bit_helpers(engine: Evaluator, source: str, expected: object) -> None:
    assert value_of(engine, source) == expected


@pytest.mark.parametrize(
    ('source', 'message'),
    [
        ('setfield(0xA5, 4, 7, 16)', "16 doesn't fit in bits 4 to 7"),
        ('setfield(0, 0, 3, -1)', "-1 doesn't fit in bits 0 to 3"),
        ('bswap16(0x10000)', 'from 0 to 0xFFFF'),
        ('bswap32(-1)', 'from 0 to 0xFFFFFFFF'),
        ('signed(0x100, 8)', "256 doesn't fit in 8 bits"),
        ('unsigned(-129, 8)', "-129 doesn't fit in 8 bits"),
        ('field(1, 5, 4)', 'lo to be no more than hi'),
        ('bit(-1)', 'n to be 0 or more'),
        ('bit(2.5)', 'whole number for n, not 2.5'),
        ('bits(-1)', 'use bits\\(unsigned\\(x, 32\\)\\)'),
        ('bit(10**7)', 'limited to'),
        ('signed(1, 0)', 'at least 1 bit'),
    ],
)
def test_bit_helper_errors(engine: Evaluator, source: str, message: str) -> None:
    with pytest.raises(CalcError, match=message):
        engine.evaluate(source)


def test_bit_helpers_with_decimal_off() -> None:
    engine = Evaluator(Settings(decimal=False))
    assert value_of(engine, 'bit(3)') == 8
    assert type(value_of(engine, 'bit(3)')) is int
    assert value_of(engine, 'bits(0x29)') == [5, 3, 0]


# ----------------------------------------------------------------------------------------------
# vars, del, vars clear (#21)
# ----------------------------------------------------------------------------------------------


def test_vars_lists_variables(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert lines(run(app, capsys, 'vars')) == ['There are no variables yet']
    run(app, capsys, 'x = 5', 'f = lambda n: n * 2', 'import statistics', 'from fractions import Fraction as Fr')
    run(app, capsys, 'L = [1, 2.5]', '2 + 2')
    assert lines(run(app, capsys, 'vars')) == [
        'x = 5',
        'f = lambda n: n * 2',
        'L = [1, 2.5]',
        'import statistics',
        'from fractions import Fraction as Fr',
    ]


def test_setting_a_lambda_shows_its_source(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    assert lines(run(app, capsys, 'f = lambda n: n * 2')) == ['Set f to lambda n: n * 2']


def test_a_reassigned_math_name_is_a_variable_until_deleted(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'sqrt = 4')
    assert 'sqrt = 4' in run(app, capsys, 'vars')
    assert lines(run(app, capsys, 'del sqrt')) == ['Removed sqrt']
    assert lines(run(app, capsys, 'sqrt(9)')) == ['3']  # the math version is back
    assert 'sqrt' not in run(app, capsys, 'vars')


def test_del(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'x = 1', 'y = 2', 'z = 3')
    assert lines(run(app, capsys, 'del x, y')) == ['Removed x and y']
    assert lines(run(app, capsys, 'vars')) == ['z = 3']
    assert 'Error: There is no variable called "q"' in run(app, capsys, 'del z q')
    assert lines(run(app, capsys, 'vars')) == ['z = 3']  # nothing removed when one name is wrong
    assert 'Error: Name the variables to remove' in run(app, capsys, 'del')
    assert 'Error: There is no variable called "ans"' in run(app, capsys, 'del ans')


def test_vars_clear_keeps_ans_and_prev(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'x = 1', 'y = 2', '10', '20')
    assert lines(run(app, capsys, 'vars clear')) == ['Removed 2 variables (ans and prev are kept)']
    assert lines(run(app, capsys, 'vars')) == ['There are no variables yet']
    assert lines(run(app, capsys, 'ans + prev')) == ['30']
    assert 'Error' in run(app, capsys, 'vars nonsense')


@pytest.mark.parametrize('word', ['vars', 'save', 'load', 'saves', 'delete'])
def test_command_words_can_be_variables(app: App, capsys: pytest.CaptureFixture[str], word: str) -> None:
    # (refused before 2.5; now allowed, with a note that on its own the word still runs the command)
    out = run(app, capsys, f'{word} = 3')
    assert f'Set {word} to 3' in out and f'"{word}" is also a command' in out
    assert lines(run(app, capsys, f'{word} + 1')) == ['4']  # an expression, since it's a variable now


def test_python_vars_still_works(app: App, capsys: pytest.CaptureFixture[str]) -> None:
    run(app, capsys, 'x = 1')
    assert "'x': 1" in run(app, capsys, 'vars()')


# ----------------------------------------------------------------------------------------------
# save, load, saves, delete, saves clear (#21)
# ----------------------------------------------------------------------------------------------

SAVEABLE: list[Any] = [
    None,
    True,
    False,
    0,
    -(10**50),
    1.5,
    float('inf'),
    D('3.14159265358979323846264338327950288'),  # every digit
    D('-Infinity'),
    Fraction(1, 3),
    complex(1, -2),
    'text, with "quotes"',
    [1, [2, [3]]],
    (1, D('2.5'), 'x'),
    {1, 2},
    frozenset({3}),
    {'a': 1, 2: [3], (4, 5): None},
    [],
    {},
]


@pytest.mark.parametrize('value', SAVEABLE, ids=repr)
def test_encode_round_trip(value: Any) -> None:
    encoded = json.loads(json.dumps(encode(value)))
    decoded = decode(encoded)
    assert decoded == value
    assert type(decoded) is type(value)


@pytest.mark.parametrize(
    'value',
    [print, object(), range(3), b'bytes', Decimal, [1, print]],
    ids=['function', 'object', 'range', 'bytes', 'class', 'list-of-function'],  # (repr(object()) varies)
)
def test_unsaveable(value: Any) -> None:
    with pytest.raises(Unsaveable):
        encode(value)


@pytest.mark.parametrize(
    'data',
    [
        None,
        {},
        {'type': 'decimal'},
        {'type': 'decimal', 'value': 'abc'},
        {'type': 'int', 'value': 5},
        {'type': 'list'},
        {'type': 'set', 'items': [{'type': 'list', 'items': []}]},  # unhashable
        {'type': 'dict', 'items': [[1]]},
        {'type': 'mystery', 'value': '1'},
    ],
)
def test_decode_rejects_damage(data: Any) -> None:
    with pytest.raises(ValueError):
        decode(data)


def test_save_and_load_round_trip(app: App, capsys: pytest.CaptureFixture[str], saving: Path) -> None:
    run(app, capsys, 'x = 1.25', 'big = 2**200', 'name = "Bryan"', 'L = [1, (2, 3), {4: None}]')
    run(
        app, capsys, 'f = lambda n: n * x', 'import statistics', 'from fractions import Fraction as Fr', 'h = Fr(1, 3)'
    )
    out = run(app, capsys, 'save work')
    assert lines(out)[0] == f'Saved 8 variables as "work" ({saving / "work.json"})'
    before = app.modes['calc'].engine.variables()  # type: ignore[attr-defined]

    run(app, capsys, 'reset')
    assert lines(run(app, capsys, 'vars')) == ['There are no variables yet']
    out = run(app, capsys, 'load work')
    assert lines(out)[0].startswith('Loaded 8 variables from "work": ')
    after = app.modes['calc'].engine.variables()  # type: ignore[attr-defined]
    assert set(after) == set(before)
    for name in ('x', 'big', 'name', 'L', 'h'):
        assert after[name] == before[name]
        assert type(after[name]) is type(before[name])
    assert lines(run(app, capsys, 'f(2)')) == ['2.5']  # the lambda was run again, and uses x
    assert lines(run(app, capsys, 'statistics.mean([1, 2])')) == ['1.5']
    assert 'f = lambda n: n * x' in run(app, capsys, 'vars')


def test_load_doesnt_touch_ans(app: App, capsys: pytest.CaptureFixture[str], saving: Path) -> None:
    del saving
    run(app, capsys, 'x = 1', 'save s', '42')
    run(app, capsys, 'load s')
    assert lines(run(app, capsys, 'ans')) == ['42']


def test_save_skips_what_it_cant_save(app: App, capsys: pytest.CaptureFixture[str], saving: Path) -> None:
    del saving
    run(app, capsys, 'x = 1', 'g = sqrt', 'p = print')
    out = lines(run(app, capsys, 'save s'))
    assert out[0].startswith('Saved 1 variable as "s"')
    assert out[1].startswith('(not saved: g, p. Only numbers, text')


def test_save_replacing_and_errors(app: App, capsys: pytest.CaptureFixture[str], saving: Path) -> None:
    assert 'Error: There are no variables to save' in run(app, capsys, 'save s')
    run(app, capsys, 'p = print')
    assert 'Error: There are no variables that can be saved' in run(app, capsys, 'save s')
    run(app, capsys, 'x = 1')
    run(app, capsys, 'save s')
    assert 'Replace the 1 variable saved as "s" on' in run(app, capsys, 'save s')  # (asks since 2.5)
    assert 'Saved 1 variable as "s"' in run(app, capsys, 'y')
    assert "can't be used as a name" in run(app, capsys, 'save a/b')
    assert "can't be used as a name" in run(app, capsys, 'save a b')
    assert 'Error: Give a name' in run(app, capsys, 'save')
    assert list(saving.iterdir()) == [saving / 's.json']  # no temporary files left behind


def test_load_overwrites_and_says_so(app: App, capsys: pytest.CaptureFixture[str], saving: Path) -> None:
    del saving
    run(app, capsys, 'x = 1', 'y = 2', 'save s', 'x = 100', 'z = 3')
    out = lines(run(app, capsys, 'load s'))
    assert out == ['Loaded 2 variables from "s": x, y', '(replaced the current x, y)']
    assert lines(run(app, capsys, 'x + z')) == ['4']


def test_load_reports_bad_entries_and_loads_the_rest(
    app: App, capsys: pytest.CaptureFixture[str], saving: Path
) -> None:
    saving.mkdir(parents=True)
    content = {
        'version': 1,
        'saved': '2026-11-27T09:30:00',
        'variables': {
            'good': {'type': 'int', 'value': '7'},
            'bad': {'type': 'decimal', 'value': 'nope'},
            'f': {'type': 'lambda', 'source': 'lambda: )'},
            'm': {'type': 'import', 'line': 'import no_such_module_here'},
            'weird': 5,
        },
    }
    (saving / 'hand.json').write_text(json.dumps(content), encoding='utf-8')
    out = lines(run(app, capsys, 'load hand'))
    assert out[0] == 'Loaded 1 variable from "hand": good'
    assert {line.split(':')[0] for line in out[1:]} == {
        'Could not load bad',
        'Could not load f',
        'Could not load m',
        'Could not load weird',
    }
    assert lines(run(app, capsys, 'good')) == ['7']


def test_load_errors(app: App, capsys: pytest.CaptureFixture[str], saving: Path) -> None:
    assert 'Error: There are no saved variables called "nope" (nothing has been saved yet)' in run(
        app, capsys, 'load nope'
    )
    saving.mkdir(parents=True)
    (saving / 'broken.json').write_text('{not json', encoding='utf-8')
    assert 'are damaged' in run(app, capsys, 'load broken')
    assert '(saved: broken)' in run(app, capsys, 'load nope')


def test_saves_lists_and_delete(app: App, capsys: pytest.CaptureFixture[str], saving: Path) -> None:
    del saving
    assert 'Nothing has been saved yet' in run(app, capsys, 'saves')
    run(app, capsys, 'x = 1', 'save beta', 'y = 2', 'save Alpha')
    listed = lines(run(app, capsys, 'saves'))
    assert [line.split()[:3] for line in listed] == [['Alpha', '2', 'variables'], ['beta', '1', 'variable']]
    assert 'Delete the 1 variable saved as "beta"' in run(app, capsys, 'delete beta')  # (asks since 2.5)
    assert lines(run(app, capsys, 'y')) == ['Deleted the saved variables "beta"']
    assert 'There are no saved variables called "beta" (saved: Alpha)' in run(app, capsys, 'delete beta')
    assert len(lines(run(app, capsys, 'saves'))) == 1


def test_saves_clear_asks_first(app: App, capsys: pytest.CaptureFixture[str], saving: Path) -> None:
    run(app, capsys, 'x = 1', 'save a', 'save b')
    out = run(app, capsys, 'saves clear')
    assert 'Delete all 2 saved sets of variables (a, b)? Enter "y" to confirm' in out
    assert '(Cancelled)' in run(app, capsys, 'no')
    assert len(list(saving.glob('*.json'))) == 2

    run(app, capsys, 'saves clear')
    out = run(app, capsys, '1 + 1')  # anything else cancels too, and is then handled as usual
    assert lines(out) == ['(Cancelled)', '2']
    assert len(list(saving.glob('*.json'))) == 2

    run(app, capsys, 'saves clear')
    assert 'Deleted 2 saved sets of variables' in run(app, capsys, 'y')
    assert list(saving.glob('*.json')) == []
    assert 'There are no saved variables to delete' in run(app, capsys, 'saves clear')
