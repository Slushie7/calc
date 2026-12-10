"""Calc-mode evaluation: the original regression suite plus a test for every bug fixed since."""

from dataclasses import replace
from decimal import Decimal, DivisionByZero, InvalidOperation, Overflow
from typing import Any

import pytest
from helpers import value_of

from calc.errors import CalcError
from calc.modes.calc.engine import Evaluator, Value
from calc.settings import Settings

D = Decimal


def check(result: Any, expected: Any) -> None:
    """Equal in value *and* type, all the way down (Decimal('2') and 2 are different results)."""
    assert type(result) is type(expected), f'{result!r} is a {type(result).__name__}, expected {expected!r}'
    assert result == expected
    if isinstance(expected, (list, tuple)):
        for got, want in zip(result, expected, strict=True):
            check(got, want)
    if isinstance(expected, dict):
        for (got_key, got_value), (want_key, want_value) in zip(result.items(), expected.items(), strict=True):
            check(got_key, want_key)
            check(got_value, want_value)


def evaluate(source: str, **overrides: Any) -> Any:
    return value_of(Evaluator(replace(Settings(clipboard=False), **overrides)), source)


# ----------------------------------------------------------------------------------------------
# Independent expressions: (source, expected value or exception, setting overrides)
# ----------------------------------------------------------------------------------------------

CASES: list[tuple[str, Any, dict[str, Any]]] = [
    # --- math namespace is Decimal-aware ---------------------------------------------------
    ('sqrt(9)+1', D(4), {}),
    ('log10(100)+1', D(3), {}),
    ('factorial(5)', D(120), {}),
    ('sin(0)+1', D(1), {}),
    ('hypot(3,4)', D(5), {}),
    ('gcd(12,18)', D(6), {}),
    ('pow(2,10)', D(1024), {}),
    ('math.sqrt(9)+1', D(4), {}),
    ('math.pow(2,3)', D(8), {}),
    ('2*pi > 6', True, {}),
    ('sqrt(2)', D('1.414213562373095048801688724'), {}),
    ('exp(0)', D(1), {}),
    ('isqrt(17)', D(4), {}),
    ('isnan(1)', False, {}),
    ('sqrt(-1)', ValueError, {}),
    ('exp(10000000)', Overflow, {}),  # e**10,000,000 is past Decimal's largest exponent
    # --- full-precision log, floor and friends (new) ---------------------------------------
    ('log(1000, 10)', D(3), {}),  # was 2.9999999999999996
    ('log(8, 2)', D(3), {}),
    ('log2(1024)', D(10), {}),
    ('log(100, 10) == log10(100)', True, {}),
    ('log(-1)', ValueError, {}),
    ('floor(Decimal("12345678901234567890.5"))', D('12345678901234567890'), {}),  # was ...7168
    ('ceil(Decimal("12345678901234567890.5"))', D('12345678901234567891'), {}),
    ('trunc(-2.7)', D(-2), {}),
    ('fabs(-2.5)', D('2.5'), {}),
    # --- precise constants (new) -----------------------------------------------------------
    ('pi', D('3.141592653589793238462643383'), {}),
    ('tau', D('6.283185307179586476925286767'), {}),
    ('e', D('2.718281828459045235360287471'), {}),
    ('math.pi', D('3.141592653589793238462643383'), {}),
    ('pi', D('3.1415926535897932384626433832795028841971693993751'), {'precision': 50}),
    ('tau', D('6.2831853071795864769252867665590057683943387987502'), {'precision': 50}),
    ('e', D('2.7182818284590452353602874713526624977572470937000'), {'precision': 50}),
    # --- builtins that need ints accept whole Decimals (new) --------------------------------
    ('hex(255)', '0xff', {}),
    ('bin(5)', '0b101', {}),
    ('chr(65)', 'A', {}),
    ('list(range(3))', [0, 1, 2], {}),
    ('sum(range(1, 101))', 5050, {}),
    ('hex(2.5)', TypeError, {}),
    ("format(255, 'x')", 'ff', {}),
    ("format(255, '08b')", '11111111', {}),
    ("format(2.5, '.3f')", '2.500', {}),
    # --- literals and lambdas (new) --------------------------------------------------------
    ('sum(x*2 for x in range(3))', D(6), {}),
    ('(lambda x: x*1.5)(2)', D('3'), {}),
    # --- precision is not silently truncated -----------------------------------------------
    ('1.2345678901234567890123456789012345678901', D('1.2345678901234567890123456789012345678901'), {}),
    ('Decimal("1.2345678901234567890123456789012345")', D('1.2345678901234567890123456789012345'), {}),
    ('1.500', D('1.5'), {}),
    ('100', D(100), {}),
    ('2**100', D('1.267650600228229401496703205E+30'), {}),
    ('2**100', D('1267650600228229401496703205376'), {'precision': 50}),
    ('factorial(30)', D('265252859812191058636308480000000'), {}),  # exact, so written out in full
    ('0*-1', D(0), {}),  # not -0
    # --- numeric literal forms --------------------------------------------------------------
    ('1e5', D(100000), {}),
    ('2.5e-3', D('0.0025'), {}),
    ('1_000_000', D(1000000), {}),
    ('1.5E+3', D(1500), {}),
    ('5.', D(5), {}),  # new
    ('5.e3', D(5000), {}),  # new
    ('5.real', D(5), {}),
    ('.5', D('0.5'), {}),
    ('x.5', SyntaxError, {}),  # was a confusing NameError
    # --- financial suffixes ----------------------------------------------------------------
    ('5k', D(5000), {'suffixes': 'financial'}),
    ('5K', D(5000), {'suffixes': 'financial'}),  # was "Invalid numeric literal"
    ('.5k', D(500), {'suffixes': 'financial'}),
    ('2.5m', D(2500000), {'suffixes': 'financial'}),
    ('2M', D(2000000), {'suffixes': 'financial'}),  # was "Invalid numeric literal"
    ('3b', D(3000000000), {'suffixes': 'financial'}),
    ('3B', D(3000000000), {'suffixes': 'financial'}),
    ('13 + 202.2k + 1m', D(1202213), {'suffixes': 'financial'}),
    ('5G', CalcError, {'suffixes': 'financial'}),
    # --- metric suffixes (most were rejected by the tokenizer) -------------------------------
    ('5k', D(5000), {}),
    ('4.7K', D(4700), {}),
    ('2.5m', D('0.0025'), {}),
    ('2M', D(2000000), {}),
    ('5G', D(5000000000), {}),
    ('2T', D(2000000000000), {}),
    ('1E', D('1E+18'), {}),  # exa; "1E5" is still an exponent
    ('1E5', D(100000), {}),
    ('2.2u', D('0.0000022'), {}),
    ('2.2µ', D('0.0000022'), {}),
    ('3n', D('3E-9'), {}),
    ('1p', D('1E-12'), {}),
    ('3b', CalcError, {}),
    ('1.23456789012345678901234567890123456789k', D('1234.56789012345678901234567890123456789'), {}),
    # --- malformed literals are reported, not turned into a NameError ------------------------
    ('1.2.3', CalcError, {}),
    ('5k5', CalcError, {}),
    ('0x1G', CalcError, {}),
    ('0o17', CalcError, {}),  # octal isn't supported
    ('1_000_', CalcError, {}),
    ('5kg', CalcError, {}),
    # --- percent vs modulo ------------------------------------------------------------------
    ('50%', D('0.5'), {}),
    ('3%+1', D('1.03'), {}),
    ('1/50%', D(2), {}),
    ('50%*2', D(1), {}),
    ('10%3', D(1), {}),
    ('10% 3', D(1), {}),
    ('10 % 3', D(1), {}),
    ('10%(2+3)', D(0), {}),
    ('10 mod 3', D(1), {}),
    ('5 mod 2', D(1), {}),
    ('5mod 2', CalcError, {}),  # a literal must end at an operator or space
    # --- comma grouping ---------------------------------------------------------------------
    ('1,234,567', D(1234567), {'commas': True}),
    ('1,000.5', D('1000.5'), {'commas': True}),
    ('1,000%', D(10), {'commas': True}),
    ('2*(1,000+5)', D(2010), {'commas': True}),
    ('max(1,234)', D(234), {'commas': True}),
    ('hypot(3,4)', D(5), {'commas': True}),
    ('1,23', CalcError, {'commas': True}),
    ('1,2345', CalcError, {'commas': True}),
    ('1234,567', CalcError, {'commas': True}),
    ('1,23', CalcError, {}),
    ('max(1,23)', D(23), {}),
    ('[1,2]', [D(1), D(2)], {}),
    # --- bracket repair ---------------------------------------------------------------------
    ('(1+2', D(3), {}),
    ('2*(3+(4', D(14), {}),
    ('[1,2', [D(1), D(2)], {}),
    ('{1:2', {D(1): D(2)}, {}),
    ('max(1,2', D(2), {}),
    ('[(1+2', [D(3)], {}),
    ('(', SyntaxError, {}),
    ('max(', SyntaxError, {}),
    ('(#', SyntaxError, {}),
    ('(1+2 #', D(3), {}),  # comment stripped first, then repaired
    ('2*(3+4))', SyntaxError, {}),
    ('(1]', SyntaxError, {}),
    # --- comments and strings ---------------------------------------------------------------
    ('2+2 # a note', D(4), {}),
    ('# just a note', None, {}),
    ('"#"', '#', {}),
    ('len("abc")', 3, {}),
    ('"1"', '1', {}),
    ('"5k"', '5k', {}),
    # --- blank input ------------------------------------------------------------------------
    ('', None, {}),
    ('   ', None, {}),
    # --- errors -----------------------------------------------------------------------------
    ('1/0', DivisionByZero, {}),
    ('0/0', InvalidOperation, {}),
    ('undefined_name', NameError, {}),
    ('if = 4', CalcError, {}),
    ('sum = 5', CalcError, {}),
    ('mod = 2', CalcError, {}),
    ('__dec__ = 2', CalcError, {}),
    ('*3', CalcError, {}),  # a line can't start with "*" (use "*= 3")
    ('-= 3', CalcError, {}),  # nothing to continue from yet
    # --- hex and binary literals (new) -------------------------------------------------------
    ('0x1F', D(31), {}),
    ('0XFF', D(255), {}),
    ('0b1010', D(10), {}),
    ('0xff_ff', D(65535), {}),
    ('0x1E', D(30), {}),  # not 1 exa: hex digits come first
    ('0x10 + 0b10 + 10', D(28), {}),
    ('0x1F', 31, {'decimal': False}),
    ('0b', D(0), {'suffixes': 'financial'}),  # still "0 billion"
    # --- bitwise operators on whole Decimals (new) --------------------------------------------
    ('0xFF & 0x0F', D(15), {}),
    ('0xF0 | 0x0F', D(255), {}),
    ('0xFF ^ 0x0F', D(240), {}),
    ('1 << 10', D(1024), {}),
    ('1024 >> 3', D(128), {}),
    ('~5', D(-6), {}),
    ('{1, 2} & {2, 3}', {D(2)}, {}),  # sets keep their meaning
    ('True | False', True, {}),
    ('2.5 & 1', TypeError, {}),
    ('0xFF & 0x0F', 15, {'decimal': False}),
    # --- leading minus is a negative number, not "ans -" (new) --------------------------------
    ('-5+6', D(1), {}),
    ('-5', D(-5), {}),
    ('+5', D(5), {}),
    # --- float mode (was broken: "5k" gave 125, math mixed Decimals into float results) ------
    ('5k', 5000, {'decimal': False}),
    ('2.5k', 2500.0, {'decimal': False}),
    ('5m', 0.005, {'decimal': False}),
    ('50%', 0.5, {'decimal': False}),
    ('0.1 + 0.2', 0.30000000000000004, {'decimal': False}),
    ('sqrt(2)*1.5', 2.121320343559643, {'decimal': False}),
    ('pi*2.0', 6.283185307179586, {'decimal': False}),
    ('math.sqrt(4)', 2.0, {'decimal': False}),
    ('1e400', float('inf'), {'decimal': False}),
]


@pytest.mark.parametrize(('source', 'expected', 'overrides'), CASES, ids=[f'{c[0]!r}-{c[2]}' for c in CASES])
def test_expression(source: str, expected: Any, overrides: dict[str, Any]) -> None:
    if isinstance(expected, type) and issubclass(expected, BaseException):
        with pytest.raises(expected):
            evaluate(source, **overrides)
    else:
        check(evaluate(source, **overrides), expected)


# ----------------------------------------------------------------------------------------------
# Sequences: lines that depend on earlier ones
# ----------------------------------------------------------------------------------------------


def run_sequence(engine: Evaluator, steps: list[tuple[str, Any]]) -> None:
    for source, expected in steps:
        if isinstance(expected, type) and issubclass(expected, BaseException):
            with pytest.raises(expected):
                engine.evaluate(source)
        else:
            check(value_of(engine, source), expected)


def test_variables_and_previous_results(engine: Evaluator) -> None:
    run_sequence(
        engine,
        [
            ('x=9', D(9)),
            ('x', D(9)),
            ('y = .5', D('0.5')),
            ('z=x**y', D(3)),
            ('__', D('0.5')),
            ('x', D(9)),
            ('v=.9', D('0.9')),
            ('3*(x-1)', D(24)),
            ('prev', D('0.9')),  # evaluating "prev" makes it the new ans, and 24 the new prev
            ('__', D(24)),
            ('ans * 2', D(48)),
        ],
    )


def test_assignment_forms(engine: Evaluator) -> None:
    run_sequence(
        engine,
        [
            ('x2 = 5', D(5)),
            ('x2', D(5)),
            ('x2 == 5', True),
            ('x2 != 5', False),
            ('x2 <= 5', True),
            ('  x3 = 7', D(7)),
            ('x3', D(7)),
            ('x4 = # nothing', CalcError),
        ],
    )


def test_updating_the_last_result(engine: Evaluator) -> None:
    run_sequence(
        engine,
        [
            ('10', D(10)),
            ('+= 5', D(15)),
            (' *=2', D(30)),
            ('%= 7', D(2)),
            ('-= 1', D(1)),
            ('**= 3', D(1)),
            ('+= 9 # comment', D(10)),
            ('//= 3', D(3)),
            ('<<= 2', D(12)),
            ('|= 1', D(13)),
            ('/= (1 + 1', D('6.5')),  # brackets are still closed for you
            ('-5', D(-5)),  # just a number
        ],
    )


def test_updating_variables(engine: Evaluator) -> None:
    run_sequence(
        engine,
        [
            ('x = 4', D(4)),
            ('x += 1', D(5)),
            ('x', D(5)),
            ('x **= 2', D(25)),
            ('x -= -5', D(30)),
            ('x &= 0xF', D(14)),
            ('s = "a"', 'a'),
            ('s += "b"', 'ab'),
            ('undefined_name += 1', NameError),
            ('x +=', CalcError),
            ('sum += 1', CalcError),
        ],
    )


@pytest.mark.parametrize(
    ('line', 'hint'),
    [('*3', '"*= 3"'), ('/ 2', '"/= 2"'), ('mod 7', '"%= 7"'), ('** 2', '"**= 2"'), ('& 0xF', '"&= 0xF"')],
)
def test_lines_starting_with_an_operator_explain_op_equals(engine: Evaluator, line: str, hint: str) -> None:
    engine.evaluate('10')
    with pytest.raises(CalcError, match=hint.replace('*', r'\*')):
        engine.evaluate(line)


def test_comparisons_are_not_augmented_assignments(engine: Evaluator) -> None:
    run_sequence(engine, [('x = 3', D(3)), ('x <= 3', True), ('x >= 4', False), ('x != 3', False), ('x == 3', True)])


def test_percent_attaches_to_literals_not_names(engine: Evaluator) -> None:
    run_sequence(engine, [('q=25', D(25)), ('1+q/(q%)', SyntaxError), ('1+q/(q*1%)', D(101))])


def test_failed_evaluation_leaves_results_alone(engine: Evaluator) -> None:
    run_sequence(engine, [('1', D(1)), ('2', D(2)), ('1/0', DivisionByZero)])
    assert (engine.ans, engine.prev) == (D(2), D(1))


def test_none_result_leaves_ans_alone(engine: Evaluator) -> None:
    run_sequence(engine, [('7', D(7))])
    outcome = engine.evaluate('[].append(1)')
    assert outcome == Value(None)
    assert engine.ans == D(7)


def test_lambda_keeps_its_own_numbers(engine: Evaluator) -> None:
    # used to give 16: the lambda's 2 was a temporary name that the calling line reused for its 4
    engine.evaluate('f = lambda x: x*2 + 0.5')
    check(value_of(engine, 'f(4)'), D('8.5'))


def test_reset_forgets_variables(engine: Evaluator) -> None:
    run_sequence(engine, [('x = 1', D(1))])
    engine.reset()
    assert engine.ans is None
    with pytest.raises(NameError):
        engine.evaluate('x')


# ----------------------------------------------------------------------------------------------
# The namespace belongs to the user, and the calculator's internals stay out of it
# ----------------------------------------------------------------------------------------------


def test_assignments_cannot_break_the_calculator(engine: Evaluator) -> None:
    # In the old single-namespace design, "_config = 5" replaced the real config and broke everything
    for name in ('_config', 'Evaluator', 'settings', 'tokenize', 'CalcError'):
        check(value_of(engine, f'{name} = 5'), D(5))
    check(value_of(engine, '1 + 1'), D(2))


def test_user_variables_stay_in_the_namespace(engine: Evaluator) -> None:
    engine.evaluate('my_var = 3')
    assert engine.namespace['my_var'] == 3
    from calc.modes.calc import engine as engine_module

    assert not hasattr(engine_module, 'my_var')


def test_reassigned_library_names_survive_a_decimal_toggle(engine: Evaluator) -> None:
    engine.evaluate('pi = 3')
    engine.settings.decimal = False
    check(value_of(engine, 'pi'), D(3))
    check(value_of(engine, 'sqrt(4.0)'), 2.0)  # untouched names switch to float math
    engine.settings.decimal = True
    check(value_of(engine, 'pi'), D(3))
    check(value_of(engine, 'sqrt(4)'), D(2))


def test_constants_follow_the_precision(engine: Evaluator) -> None:
    check(value_of(engine, 'pi'), D('3.141592653589793238462643383'))
    engine.settings.precision = 10
    check(value_of(engine, 'pi'), D('3.141592654'))
    check(value_of(engine, 'math.pi'), D('3.141592654'))


# ----------------------------------------------------------------------------------------------
# Sum mode
# ----------------------------------------------------------------------------------------------


def test_sum_mode_keeps_a_running_total(engine: Evaluator) -> None:
    engine.toggle_sum()
    for source, total in [('5-3', '2'), ('9', '11'), ('2.5', '13.5'), ('-4', '9.5')]:
        engine.evaluate(source)
        assert str(engine.sum_total) == total


def test_sum_mode_reports_what_was_added(engine: Evaluator) -> None:
    engine.toggle_sum()
    assert engine.evaluate('-4') == Value(D(-4), summed=D(-4))
    assert engine.evaluate('"text"') == Value('text')  # not a number, so not added


def test_sum_mode_ignores_non_finite_results(engine: Evaluator) -> None:
    engine.toggle_sum()
    engine.evaluate('5')
    engine.evaluate('Decimal("nan")')
    engine.evaluate('Decimal("inf")')
    assert engine.sum_total == 5


def test_sum_mode_adds_float_results(settings: Settings) -> None:
    # used to be skipped silently, which made sum mode useless with "decimal off"
    settings.decimal = False
    engine = Evaluator(settings)
    engine.toggle_sum()
    engine.evaluate('0.1')
    engine.evaluate('0.2')
    assert engine.sum_total == D('0.3')


def test_bare_sum_is_the_running_total(engine: Evaluator) -> None:
    # used to raise NameError: name 'config' is not defined
    engine.toggle_sum()
    engine.evaluate('5')
    check(value_of(engine, 'sum * 2'), D(10))  # also adds 10, since sum mode is on
    assert engine.sum_total == 15
    engine.toggle_sum()
    check(value_of(engine, 'sum + 1'), D(16))  # the last total, once sum mode is off
    check(value_of(engine, 'sum([1, 2])'), D(3))  # sum(...) is still the builtin


def test_assignments_are_not_added_to_the_sum(engine: Evaluator) -> None:
    engine.toggle_sum()
    engine.evaluate('x = 5')
    assert engine.sum_total == 0


# ----------------------------------------------------------------------------------------------
# Float fallback
# ----------------------------------------------------------------------------------------------


def test_float_fallback_when_decimal_cant_mix(engine: Evaluator) -> None:
    engine.evaluate('import random')
    engine.evaluate('random.seed(1)')
    outcome = engine.evaluate('random.random() * 5')
    assert isinstance(outcome, Value)
    assert isinstance(outcome.value, float)
    assert outcome.fallback is not None and 'TypeError' in outcome.fallback
    assert engine.ans == outcome.value


def test_float_fallback_converts_decimal_variables(engine: Evaluator) -> None:
    engine.evaluate('import random')
    engine.evaluate('x = 2')
    outcome = engine.evaluate('x * random.random()')
    assert isinstance(outcome, Value) and isinstance(outcome.value, float) and outcome.fallback
    assert engine.namespace['x'] == D(2)  # the real variable is untouched


def test_float_fallback_for_invalid_operations(engine: Evaluator) -> None:
    outcome = engine.evaluate('(-8) ** (1/3)')  # Decimal can't raise a negative number to a fractional power
    assert isinstance(outcome, Value) and outcome.fallback is not None
    assert outcome.value == (-8.0) ** (1 / 3)  # a complex number, as in Python


def test_whole_number_floor_division_is_exact_at_any_size(engine: Evaluator) -> None:
    # used to need the float fallback: the quotient has more digits than the precision
    outcome = engine.evaluate('10**30 // 3')
    assert isinstance(outcome, Value) and outcome.fallback is None
    assert outcome.value == 10**30 // 3


def test_calls_that_need_ints_get_them_without_a_fallback_note(engine: Evaluator) -> None:
    engine.evaluate('from fractions import Fraction')
    outcome = engine.evaluate('Fraction(1, 3)')  # Fraction wants ints, not Decimals
    assert isinstance(outcome, Value) and str(outcome.value) == '1/3' and outcome.fallback is None


def test_no_fallback_when_floats_fail_too(engine: Evaluator) -> None:
    with pytest.raises(InvalidOperation):  # the original error, not the float one
        engine.evaluate('0/0')
    with pytest.raises(TypeError, match='has no len'):
        engine.evaluate('len(5)')


def test_no_fallback_note_in_float_mode(settings: Settings) -> None:
    settings.decimal = False
    outcome = Evaluator(settings).evaluate('Decimal(1) + 1.5')
    assert isinstance(outcome, Value) and outcome.value == 2.5 and outcome.fallback is None


def test_no_fallback_for_ordinary_results(engine: Evaluator) -> None:
    outcome = engine.evaluate('1/3')
    assert isinstance(outcome, Value) and outcome.fallback is None


def test_fallback_with_assignment(engine: Evaluator) -> None:
    engine.evaluate('import random')
    outcome = engine.evaluate('r = random.random() + 1')
    assert isinstance(outcome, Value) and outcome.target == 'r' and outcome.fallback
    assert isinstance(engine.namespace['r'], float)


# ----------------------------------------------------------------------------------------------
# Imports
# ----------------------------------------------------------------------------------------------


def test_imports_bind_names(engine: Evaluator) -> None:
    engine.evaluate('import statistics')
    engine.evaluate('from fractions import Fraction')
    engine.evaluate('import base64 as b64')
    check(value_of(engine, 'statistics.median([1, 3, 5])'), D(3))
    assert str(value_of(engine, 'Fraction(0.25)')) == '1/4'
    assert value_of(engine, 'b64.b64encode(b"hi")') == b'aGk='


def test_import_math_keeps_the_decimal_aware_version(engine: Evaluator) -> None:
    # used to replace it with the real math module, so "math.sqrt(9)+1" raised TypeError
    engine.evaluate('import math')
    check(value_of(engine, 'math.sqrt(9)+1'), D(4))
    engine.evaluate('from math import sqrt as root, pi')
    check(value_of(engine, 'root(2)'), D('1.414213562373095048801688724'))
    engine.evaluate('import math as m')
    check(value_of(engine, 'm.floor(2.5)'), D(2))


def test_dotted_import_binds_the_top_level_package(engine: Evaluator) -> None:
    # "import os.path" used to bind the unusable name "os.path"
    engine.evaluate('import os.path')
    assert value_of(engine, 'os.path.basename("a/b.txt")') == 'b.txt'


def test_from_import_finds_submodules(engine: Evaluator) -> None:
    engine.evaluate('from xml import dom')
    import xml.dom

    assert engine.namespace['dom'] is xml.dom


def test_import_with_a_comment(engine: Evaluator) -> None:
    engine.evaluate('import statistics  # for median')
    assert 'statistics' in engine.namespace


def test_failed_import_binds_nothing(engine: Evaluator) -> None:
    with pytest.raises(ImportError):
        engine.evaluate('import statistics, definitely_not_a_real_module')
    assert 'statistics' not in engine.namespace


@pytest.mark.parametrize(
    ('source', 'error'),
    [
        ('from math import *', CalcError),
        ('from . import x', CalcError),
        ('import definitely_not_a_real_module', ImportError),
        ('from math import nope', ImportError),
        ('from fractions import nope', ImportError),
        ('import 5', CalcError),
    ],
)
def test_bad_imports(engine: Evaluator, source: str, error: type[Exception]) -> None:
    with pytest.raises(error):
        engine.evaluate(source)


# ----------------------------------------------------------------------------------------------
# Extreme input (found in the second bug hunt)
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('source', 'expected'),
    [
        ('sin(1e9999999999)', ValueError),  # used to hang building a 10-billion-digit int
        ('hex(1e9999999999)', TypeError),
        ('1e9999999999 & 1', TypeError),
        ('1e9999999999', D('1E+9999999999')),
        ('+'.join(['1'] * 3000), D(3000)),  # used to hit Python's recursion limit
        ('|'.join(['1'] * 3000), D(1)),
    ],
    ids=['sin-huge', 'hex-huge', 'bitwise-huge', 'huge', 'long-sum', 'long-or'],
)
def test_extreme_input(source: str, expected: Any) -> None:
    if isinstance(expected, type) and issubclass(expected, BaseException):
        with pytest.raises(expected):
            evaluate(source)
    else:
        check(evaluate(source), expected)


def test_long_pasted_sums_work() -> None:
    check(evaluate('+'.join(['1'] * 10_000)), D(10_000))


def test_expressions_too_long_to_compile_get_a_clear_message() -> None:
    # Python's compiler gives up at about 15,000 nested operations: a one-line error, never a crash
    with pytest.raises(CalcError, match='too long'):
        evaluate('+'.join(['1'] * 30_000))


def test_float_fallback_with_a_huge_ans(engine: Evaluator) -> None:
    engine.evaluate('1e9999999999')
    engine.evaluate('import random')
    outcome = engine.evaluate('ans * random.random()')  # used to hang converting ans to an int
    assert isinstance(outcome, Value) and outcome.value == float('inf')


def test_float_mode_accepts_decimals_left_over_from_decimal_mode(engine: Evaluator) -> None:
    engine.evaluate('x = 1.5')
    engine.evaluate('2.5')
    engine.settings.decimal = False
    for line, expected in [('ans * 1.5', 3.75), ('x + 0.25', 1.75)]:
        outcome = engine.evaluate(line)
        assert isinstance(outcome, Value)
        assert outcome.value == expected and outcome.fallback is None  # quietly converted


@pytest.mark.parametrize(
    ('source', 'expected'),
    [
        ('1 | 2 | 4', D(7)),
        ('(0xF0 | 0x0F) & ~0x1', D(254)),
        ('[1 & 1, (2 | 1) ^ 3]', [D(1), D(0)]),
        ('max(1 << 2, 3 >> (1 & 1))', D(4)),
        ('(lambda a: a & 0xF)(0x1F)', D(15)),
    ],
)
def test_nested_bitwise_operators_stay_decimal(source: str, expected: Any) -> None:
    outcome = Evaluator(Settings(clipboard=False)).evaluate(source)
    assert isinstance(outcome, Value) and outcome.fallback is None  # no fallback needed
    check(outcome.value, expected)
