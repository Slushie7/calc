"""Calc mode gives Python's answers, exactly.

Regression tests for the 2.1 code audit, plus three cross-checks that would have caught most of
its findings: Decimal mode against float mode, Decimal mode against exact Fractions, and a
property test over random operands.
"""

import math
import sys
import time
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from typing import Any

import pytest
from helpers import run, value_of

from calc.app import App
from calc.errors import CalcError
from calc.modes.calc import mathlib
from calc.modes.calc.engine import Evaluator, Value
from calc.settings import Settings

D = Decimal


def evaluator(**overrides: Any) -> Evaluator:
    return Evaluator(replace(Settings(clipboard=False), **overrides))


def evaluate(source: str, **overrides: Any) -> Any:
    return value_of(evaluator(**overrides), source)


def outcome_of(engine: Evaluator, source: str) -> Value:
    outcome = engine.evaluate(source)
    assert isinstance(outcome, Value), outcome
    return outcome


# ----------------------------------------------------------------------------------------------
# H1: floor division and modulo
# ----------------------------------------------------------------------------------------------

SIGNED_PAIRS = [(a, b) for a in (7, -7) for b in (2, -2)]


@pytest.mark.parametrize(('a', 'b'), SIGNED_PAIRS)
def test_floor_division_and_modulo_match_ints(a: int, b: int) -> None:
    # Decimal's own // and % truncate toward zero: -7 // 2 used to be -3
    assert evaluate(f'{a} // {b}') == a // b
    assert evaluate(f'{a} % {b}') == a % b
    assert evaluate(f'{a} mod {b}') == a % b
    assert evaluate(f'divmod({a}, {b})') == divmod(a, b)
    engine = evaluator()
    engine.evaluate(f'x = {a}')
    assert value_of(engine, f'x //= {b}') == a // b
    engine.evaluate(f'x = {a}')
    assert value_of(engine, f'x %= {b}') == a % b


@pytest.mark.parametrize('a', ['-7', '7', '-7.5', '7.5', '0.3', '-0.3', '10', '-1E+40'])
@pytest.mark.parametrize('b', ['2', '-2', '0.25', '-0.7', '3'])
def test_floor_division_and_modulo_match_exact_fractions(a: str, b: str) -> None:
    fa, fb = Fraction(a), Fraction(b)
    quotient = evaluate(f'{a} // {b}')
    remainder = evaluate(f'{a} % {b}')
    assert isinstance(quotient, Decimal) and isinstance(remainder, Decimal)
    assert Fraction(quotient) == fa // fb
    assert Fraction(remainder) == fa % fb


def test_floor_division_results_stay_decimal() -> None:
    assert type(evaluate('-7 // 2')) is Decimal
    assert evaluate('divmod(-7.5, 2)') == (D(-4), D('0.5'))


# ----------------------------------------------------------------------------------------------
# H2: round
# ----------------------------------------------------------------------------------------------


def test_round_is_exact_without_a_fallback() -> None:
    engine = evaluator()
    outcome = outcome_of(engine, 'round(2.675, 2)')
    assert outcome.value == D('2.68') and outcome.fallback is None  # a float gives 2.67
    assert value_of(engine, 'round(1.23456789012345678901234567, 20)') == D('1.23456789012345678901')


@pytest.mark.parametrize(
    'number', ['2.675', '2.665', '-2.675', '0.125', '1234.5678', '-0.5', '0.5', '1.5', '2.5', '99.995', '7']
)
@pytest.mark.parametrize('ndigits', [None, 0, 1, 2, -1, -2])
def test_round_matches_exact_fractions(number: str, ndigits: int | None) -> None:
    # Fraction rounds exactly, with ties to even, as Python's round does
    expected = round(Fraction(number)) if ndigits is None else round(Fraction(number), ndigits)
    source = f'round({number})' if ndigits is None else f'round({number}, {ndigits})'
    result = evaluate(source)
    assert isinstance(result, Decimal)
    assert Fraction(result) == expected


def test_round_of_floats_and_ints_is_pythons() -> None:
    assert evaluate('round(2.675, 2)', decimal=False) == 2.67
    engine = evaluator()
    engine.evaluate('import random')
    engine.evaluate('random.seed(1)')
    value = value_of(engine, 'round(random.random(), 3)')
    assert isinstance(value, float) and value == round(value, 3)


# ----------------------------------------------------------------------------------------------
# H3: no line is evaluated twice
# ----------------------------------------------------------------------------------------------


@pytest.fixture
def random_engine() -> Evaluator:
    engine = evaluator()
    engine.evaluate('import random')
    engine.evaluate('random.seed(7)')
    return engine


def test_side_effects_run_once(random_engine: Evaluator, capsys: pytest.CaptureFixture[str]) -> None:
    capsys.readouterr()
    outcome = outcome_of(random_engine, 'print("hello") or random.random() * 2')
    assert capsys.readouterr().out == 'hello\n'  # used to print twice
    assert outcome.fallback is not None  # the float multiplication is still noted
    random_engine.evaluate('L = []')
    random_engine.evaluate('L.append(1) or random.random() * 2')
    assert value_of(random_engine, 'len(L)') == 1  # used to be 2


def test_walrus_values_match_the_result(random_engine: Evaluator) -> None:
    shown = value_of(random_engine, '(y := random.random()) * 2')
    assert value_of(random_engine, 'y * 2') == shown  # y used to come from the failed first pass


def test_only_the_failing_call_is_retried(random_engine: Evaluator) -> None:
    calls: list[Any] = []

    def picky(value: Any) -> Any:
        calls.append(value)
        if isinstance(value, Decimal):
            raise TypeError('wants an int or float')
        return value * 10

    random_engine.namespace['picky'] = picky
    random_engine.namespace['log'] = []
    assert value_of(random_engine, 'log.append(1) or picky(2) + picky(3)') == 50
    assert random_engine.namespace['log'] == [1]
    assert calls == [D(2), 2, D(3), 3]  # each failing call once more, nothing else


@pytest.mark.parametrize(
    ('source', 'expected'),
    [
        ('[10, 20, 30][1]', D(20)),
        ("'ab' * 3", 'ababab'),
        ("3 * 'ab'", 'ababab'),
        ("'hello'[1:3]", 'el'),
        ("'hello'[::2]", 'hlo'),
        ('[0.1] * 3', [D('0.1')] * 3),
        ('(1, 2, 3)[-1]', D(3)),
        ('{1: "a"}[1]', 'a'),
        ('list(range(10))[2:8:3]', [D(2), D(5)]),
    ],
)
def test_common_operations_no_longer_need_the_fallback(source: str, expected: Any) -> None:
    # each of these used to raise TypeError inside Decimal arithmetic and be redone with floats
    outcome = outcome_of(evaluator(), source)
    assert outcome.value == expected and outcome.fallback is None


def test_decimal_with_fraction_stays_exact() -> None:
    engine = evaluator()
    engine.evaluate('from fractions import Fraction')
    outcome = outcome_of(engine, 'Fraction(1, 3) + 0.5')
    assert outcome.value == Fraction(5, 6) and outcome.fallback is None


def test_functions_typed_at_the_prompt_are_not_retried() -> None:
    engine = evaluator()
    engine.evaluate('f = lambda x: [1, 2][x + 0.5]')  # a TypeError, inside the user's own function
    with pytest.raises(TypeError):
        engine.evaluate('f(0)')


def test_recursive_functions_typed_at_the_prompt_go_as_deep_as_before() -> None:
    # every call goes through the call helper, which would halve the depth without more room
    engine = evaluator()
    engine.evaluate('fact = lambda n: 1 if n <= 1 else n * fact(n - 1)')
    depth = 900
    result = value_of(engine, f'fact({depth})')  # rounded to 28 digits at each step, so compare magnitudes
    assert isinstance(result, Decimal) and result.adjusted() == len(str(math.factorial(depth))) - 1
    assert sys.getrecursionlimit() == 1000  # put back afterwards


def test_frame_dependent_builtins_still_see_the_namespace() -> None:
    engine = evaluator()
    engine.evaluate('x = 5')
    assert value_of(engine, "globals()['x']") == 5
    assert 'x' in value_of(engine, 'dir()')
    assert value_of(engine, "eval('x + 1')") == 6


# ----------------------------------------------------------------------------------------------
# M1, M2: nothing hangs
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('source', 'expected', 'overrides'),
    [
        ('floor(1e9999999999)', D('1E+9999999999'), {}),
        ('trunc(1e99999999)', D('1E+99999999'), {}),
        ('ceil(1e9999999999)', D('1E+9999999999'), {}),
        ('round(1e9999999999)', D('1E+9999999999'), {}),
        ('round(1e9999999999, 2)', D('1E+9999999999'), {}),
        ('1 << 10**9', CalcError, {}),
        ('1 << 10**7', CalcError, {}),
        ('factorial(200000)', CalcError, {}),
        ('factorial(10**9)', CalcError, {}),
        ('comb(10**6, 5 * 10**5)', CalcError, {}),
        ('perm(10**6)', CalcError, {}),
        ('int(1e9999999999)', CalcError, {}),
        ('2 ** 10**9', CalcError, {'decimal': False}),
        ('pow(7, 10**8)', CalcError, {'decimal': False}),
        ('factorial(10**6)', CalcError, {'decimal': False}),
    ],
)
def test_huge_numbers_finish_quickly(source: str, expected: Any, overrides: dict[str, Any]) -> None:
    start = time.perf_counter()
    if isinstance(expected, type):
        with pytest.raises(expected):
            evaluate(source, **overrides)
    else:
        assert evaluate(source, **overrides) == expected
    assert time.perf_counter() - start < 1


def test_integer_results_up_to_the_limit_still_work() -> None:
    assert evaluate('factorial(5000)') == math.factorial(5000)  # 16,326 digits
    assert evaluate('1 << 1000') == 1 << 1000


def test_e_is_fast_at_high_precision() -> None:
    start = time.perf_counter()
    mathlib.precise_constant('e', 50_000 + 1)  # (+1: not a precision another test has cached)
    assert time.perf_counter() - start < 2  # Decimal(1).exp() took about 2 minutes


def test_e_matches_decimals_own_exp() -> None:
    from decimal import localcontext

    for digits in (1, 2, 28, 100, 1000):
        with localcontext(prec=digits):
            assert mathlib.precise_constant('e', digits) == Decimal(1).exp(), digits


def test_attributes_named_e_dont_compute_e() -> None:
    engine = evaluator(precision=5000)
    engine.evaluate('import types')
    engine.evaluate('obj = types.SimpleNamespace(e=1)')
    engine.evaluate('obj.e')
    assert 'e' not in engine._constant_digits  # used to be computed for any ".e"
    engine.evaluate('math.e')  # but the math module's e is
    assert engine._constant_digits['e'] == 5000


# ----------------------------------------------------------------------------------------------
# M6, M7
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('source', 'expected'),
    [
        ('list(map(sum, [[1, 2], [3]]))', [D(3), D(3)]),
        ('sorted([[3], [1, 1]], key=sum)', [[D(1), D(1)], [D(3)]]),
        ('sum([1, 2], 10)', D(13)),
        ('pow(2, 10, mod=3)', D(1)),
        ('pow(2, 10, 3)', D(1)),
        ('pow(10**40, 2, 10**27 + 7)', D(pow(10**40, 2, 10**27 + 7))),  # exact, with a 41-digit base
        ('10 mod 3', D(1)),
        ('(10)mod(3)', D(1)),
    ],
)
def test_sum_and_mod_stay_valid_python(source: str, expected: Any) -> None:
    assert evaluate(source) == expected


def test_sum_is_still_the_running_total() -> None:
    engine = evaluator()
    engine.toggle_sum()
    engine.evaluate('5')
    total = value_of(engine, 'sum')
    assert total == 5 and type(total) is Decimal  # shown and stored as a plain Decimal
    assert engine.sum_total == 10  # (and, as a result in sum mode, added to the total)


def test_constants_follow_precision_changes_in_stored_functions() -> None:
    engine = evaluator()
    engine.evaluate('area = lambda r: pi * r**2')
    engine.settings.precision = 50
    assert value_of(engine, 'area(1)') == mathlib.precise_constant('pi', 50)  # used to keep 28 digits
    engine.evaluate('tau_area = lambda r: math.tau * r')
    engine.settings.precision = 60
    assert value_of(engine, 'tau_area(1)') == mathlib.precise_constant('tau', 60)


# ----------------------------------------------------------------------------------------------
# L3, L4, L5, L6, L7
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize('source', ['log(0)', 'log10(0)', 'log2(0)', 'log(0, 10)', 'log(5, 0)', 'math.log(0)'])
def test_logarithms_of_zero_raise_like_math(source: str) -> None:
    with pytest.raises(ValueError, match='needs a number greater than 0'):
        evaluate(source)  # used to return -Infinity


@pytest.mark.parametrize(
    ('source', 'expected'),
    [
        ('f"{0.1 + 0.2}"', '0.3'),
        ("f'{0.1 + 0.2}'", '0.3'),
        ("f'''{0.1 + 0.2}'''", '0.3'),
        ("f'{255:x}'", 'ff'),
        ("f'{255:#06b}'", '0b11111111'),
        ("f'{1/3:.5f}'", '0.33333'),
        ("f'{2.675:.2f}'", '2.68'),
        ("f'{{literal}} {1}'", '{literal} 1'),
        ("f'{1 + 1 = }'", "1 + 1 = Decimal('2')"),
        ("f'{1 + 1=:>3}'", '1 + 1=  2'),
        ("f'{1.5!s}'", '1.5'),
        ("f'{[0.1][0]}'", '0.1'),
        ("f'{3:{2}}'", ' 3'),  # a nested field in the format spec
        ("rf'{0.5}\\n'", '0.5\\n'),
        ("'{0.1}'", '{0.1}'),  # not an f-string
    ],
)
def test_fstring_fields_use_decimals(source: str, expected: str) -> None:
    assert evaluate(source) == expected


def test_fstrings_with_commas_on() -> None:
    assert evaluate("f'{1,000 + 1}'", commas=True) == '1001'


@pytest.mark.parametrize(
    ('line', 'name'),
    [('π = 3', 'π'), ('é1 = 2', 'é1'), ('ﬁ = 4', 'fi'), ('µ = 5', 'μ')],
)
def test_names_in_any_script(line: str, name: str) -> None:
    engine = evaluator()
    outcome = outcome_of(engine, line)
    assert outcome.target == name  # stored under the name Python reads it as (NFKC)
    assert value_of(engine, line.split('=', maxsplit=1)[0].strip()) == outcome.value


def test_non_ascii_comprehension_variables() -> None:
    assert evaluate('[é1 for é1 in range(3)]') == [D(0), D(1), D(2)]


def test_invalid_names_are_refused() -> None:
    with pytest.raises(CalcError, match='not a valid variable name'):
        evaluate('x² = 4')


def test_long_integer_literals_in_float_mode() -> None:
    digits = '1' * 4400
    result = evaluate(digits, decimal=False)
    assert isinstance(result, int) and result == int(Decimal(digits))  # used to be inf
    assert evaluate(f'{digits} % 7', decimal=False) == int(Decimal(digits)) % 7


def test_augmented_assignment_is_refused_in_sum_mode() -> None:
    engine = evaluator()
    engine.toggle_sum()
    engine.evaluate('10')
    with pytest.raises(CalcError, match='enter just the amount'):
        engine.evaluate('+= 5')  # used to add ans + 5 = 15, making the sum 25
    assert engine.sum_total == 10
    engine.evaluate('x = 1')
    assert value_of(engine, 'x += 5') == 6  # a named variable is fine: it isn't added to the sum


def test_command_words_can_be_variables(capsys: pytest.CaptureFixture[str]) -> None:
    app = App(Settings(clipboard=False), copier=lambda text: None)
    assert '"debug" is also a command' in run(app, capsys, 'debug = 3')  # (refused before 2.5)
    assert 'Debug mode is currently disabled' in run(app, capsys, 'debug')  # on its own, still the command
    assert 'Set x to 3' in run(app, capsys, 'x = 3')


# ----------------------------------------------------------------------------------------------
# Decimal mode against float mode
# ----------------------------------------------------------------------------------------------

DIFFERENTIAL_CORPUS = [
    '-7 // 2',
    '-7 % 2',
    '7 % -2',
    '-7 % -2',
    '7.5 // -2',
    '-7.5 % 2',
    '5.25 % 0.5',
    'divmod(-7, 2)',
    'divmod(7.5, -2)',
    '-7 mod 3',
    '2 ** 0.5',
    '(-2) ** 3',
    '2 ** -3',
    'pow(3, 4)',
    'pow(3, 4, 5)',
    'pow(2, -1)',
    '10 / 4',
    '1/3 + 1/6',
    'sqrt(2) * sqrt(8)',
    'exp(1)',
    'log(1000, 10)',
    'log10(0.001)',
    'log2(1024)',
    'log(2.5)',
    'floor(-2.5)',
    'ceil(-2.5)',
    'trunc(-2.5)',
    'round(2.5)',
    'round(-0.5)',
    'round(1234.5678, 2)',
    'round(1234.5678, -2)',
    'round(0.125, 2)',
    'fabs(-3)',
    'abs(-4.5)',
    'max(1, 2.5)',
    'min(-1, 3)',
    'sum([1, 2.5, 3])',
    'hypot(3, 4)',
    'sin(pi / 6)',
    'cos(0)',
    'atan2(1, 1)',
    'e ** 2',
    'tau / 2',
    'factorial(10)',
    'comb(10, 3)',
    'gcd(12, 18)',
    '[1, 2, 3][1]',
    "'abc' * 2",
    '[0] * 3',
    "'hello'[1:3]",
    '1e3 + 1',
    '(1 << 4) | 1',
    '~5',
    '12 & 10',
    '7 ^ 2',
    '100 >> 2',
    'int(7.9)',
    'float(2)',
    '3 if 2 > 1 else 4',
    '(lambda x, y: x * y)(3, 4)',
    '[x * 2 for x in range(3)]',
    '5% * 3',
    '4.7k / 2',
    "f'{1/4}'",
]


def _as_floats(value: Any) -> Any:
    if isinstance(value, (list, tuple)):
        return [_as_floats(item) for item in value]
    if isinstance(value, (Decimal, int, Fraction)) and not isinstance(value, bool):
        return float(value)
    return value


def _close(a: Any, b: Any) -> bool:
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_close(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, float) and isinstance(b, float):
        return math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12)
    return bool(a == b)


@pytest.mark.parametrize('source', DIFFERENTIAL_CORPUS)
def test_decimal_mode_agrees_with_float_mode(source: str) -> None:
    exact = evaluate(source)
    plain = evaluate(source, decimal=False)
    assert _close(_as_floats(exact), _as_floats(plain)), (exact, plain)


@pytest.mark.parametrize('source', DIFFERENTIAL_CORPUS)
def test_the_corpus_needs_no_fallback(source: str) -> None:
    assert outcome_of(evaluator(), source).fallback is None
