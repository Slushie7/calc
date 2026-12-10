"""Rewriting calc-mode input as the Python that eval() runs.

- Numbers, with any suffix applied, become exact constructor calls: "5k" -> "__dec__('5E+3')", and
  "0.1" -> "__dec__('0.1')" (or float constructors with decimal off), inside the fields of
  f-strings too. An expression holds its own literals, so a lambda keeps them.
- "mod" between two operands becomes "%" (but not in "pow(2, 10, mod=3)").
- "n!" becomes a factorial call, binding tighter than anything else: "2**3!" is 2**6.
- Comments are dropped; other strings and attribute names are left alone.

Everything here works on calc mode's own tokens (tokenizer.py), so text in strings is never touched.
"""

import keyword
from decimal import Decimal, InvalidOperation
from typing import Final

from ...errors import CalcError
from ...settings import Settings, SuffixMode
from .compiler import DECIMAL_NAME, FACTORIAL_NAME, FLOAT_NAME, INDEX_NAME
from .fstrings import is_fstring_prefix, rewrite_fstring
from .tokenizer import Token, follows_dot, missing_closers, tokenize

FINANCIAL_SUFFIXES: Final[dict[str, int]] = {'k': 3, 'K': 3, 'm': 6, 'M': 6, 'b': 9, 'B': 9}

# Case matters (m is milli, M is mega), except that K is accepted for kilo since nothing else uses it
METRIC_SUFFIXES: Final[dict[str, int]] = {
    'Y': 24,  # yotta
    'Z': 21,  # zetta
    'E': 18,  # exa ("1E5" is still scientific notation; a bare "1E" is exa)
    'P': 15,  # peta
    'T': 12,  # tera
    'G': 9,  # giga
    'M': 6,  # mega
    'k': 3,  # kilo
    'K': 3,  # kilo
    'm': -3,  # milli
    'u': -6,  # micro (ASCII stand-in for µ)
    'µ': -6,  # micro sign
    'μ': -6,  # Greek mu
    'n': -9,  # nano
    'p': -12,  # pico
    'f': -15,  # femto
    'a': -18,  # atto
    'z': -21,  # zepto
    'y': -24,  # yocto
}

SUFFIX_TABLES: Final[dict[SuffixMode, dict[str, int]]] = {'metric': METRIC_SUFFIXES, 'financial': FINANCIAL_SUFFIXES}

# Operators that can't start an expression. A line starting with one gets a hint about "op=".
_BINARY_ONLY: Final = ('**', '//', '<<', '>>', '*', '/', '%', '@', '&', '|', '^')


def rewrite(source: str, settings: Settings, *, decimal: bool) -> tuple[str, str]:
    """Rewrite `source` for eval(), with the suffixes and commas settings.

    - numbers (with any suffix applied) become exact constructor calls: "5k" -> "__dec__('5E+3')",
      inside the fields of f-strings too
    - "mod" between two operands becomes "%" (but not in "pow(2, 10, mod=3)")
    - "n!" becomes a factorial call, binding tighter than anything else: "2**3!" is 2**6
    - comments are dropped; other strings and attribute names are left alone

    Returns the expression and the closing brackets needed to balance it.
    """
    table = SUFFIX_TABLES[settings.suffixes]
    tokens = tokenize(source, commas=settings.commas, suffixes=''.join(table))
    parts: list[str] = []
    previous: Token | None = None

    for index, token in enumerate(tokens):
        text = token.text
        if token.kind == 'num':
            text = _literal(_number(token, table, decimal=decimal))
            # a space stops "x.5" fusing into the single (unknown) name "x__dec__"
            if previous is not None and previous.end == token.start and previous.kind in ('ident', 'num'):
                text = ' ' + text
        elif _is_factorial(tokens, index):
            start = _operand_start(tokens, index - 1)
            if start is None:
                raise CalcError('Factorial (!) needs a number, a name or a bracket straight before it')
            # a space keeps "not(3)!" from fusing into the name "not__fact__"
            joined = start > 0 and tokens[start - 1].end == tokens[start].start and tokens[start - 1].kind == 'ident'
            parts[start] = (' ' if joined else '') + f'{FACTORIAL_NAME}(' + parts[start]
            text = ')'
        elif token.kind == 'ident' and text == 'mod' and not follows_dot(tokens, index):
            if _is_mod_operator(tokens, index):
                text = '%'
        elif (
            token.kind == 'str'
            and previous is not None
            and previous.kind == 'ident'
            and previous.end == token.start
            and is_fstring_prefix(previous.text)
        ):

            def field(expression: str) -> str:
                return _rewrite_field(expression, settings, decimal=decimal)

            text = rewrite_fstring(text, field, INDEX_NAME)
        parts.append(text)
        previous = token

    return ''.join(parts), missing_closers(tokens)


def _rewrite_field(expression: str, settings: Settings, *, decimal: bool) -> str:
    """An f-string field's expression, rewritten. In brackets, so "{1, 2}" is a tuple, as in Python.

    The constructor calls it gets may use the f-string's own quote character ("f'{0.1}'"
    becomes "f'{__dec__('0.1')}'"), which Python allows since 3.12.
    """
    rewritten, closers = rewrite(f'({expression})', settings, decimal=decimal)
    if closers:
        raise CalcError(f'Unclosed bracket in the f-string field "{{{expression}}}"')
    return rewritten


def reject_leading_operator(expr: str, source: str) -> None:
    """Explain "*3" instead of reporting a bare SyntaxError: continuing from ans now needs "*= 3".

    `expr` is the rewritten expression (where "mod" is already "%"); `source` is what was typed.
    """
    stripped = expr.lstrip()
    for operator in _BINARY_ONLY:
        if stripped.startswith(operator):
            typed = source.split('#', 1)[0].strip()
            word = 'mod' if typed[:3].lower() == 'mod' else operator
            rest = typed[len(word) :].strip() if typed.startswith(word) else ''
            example = f'"{operator}= {rest}"' if rest and len(rest) <= 20 else f'"{operator}= ..."'
            raise CalcError(f'A line can\'t start with "{word}": to apply it to the last result, use {example}')


def _number(token: Token, table: dict[str, int], *, decimal: bool) -> Decimal | int | float | complex:
    """The value of a numeric literal, with its suffix applied."""
    digits = token.digits
    if token.imaginary:  # "2j": Python's own complex number (there is no complex Decimal)
        return complex(digits.replace('_', ''))
    if token.prefixed:
        integer = int(digits, 0)  # hex or binary
        return Decimal(integer) if decimal else integer

    power = -2 if token.suffix == '%' else table.get(token.suffix, 0)
    if decimal:
        # Neither step does arithmetic, which would round to the context precision and quietly
        # shorten a literal typed with more digits than that.
        try:
            number = Decimal(digits)
        except InvalidOperation:
            raise CalcError(f'Invalid numeric literal: "{token.text}"') from None
        return _shift_exponent(number, power) if power else number

    plain: int | float
    try:
        plain = int(digits)
    except ValueError:
        if digits.replace('_', '').isdigit():
            plain = int(Decimal(digits))  # over 4,300 digits, which int() refuses but Decimal doesn't
        else:
            try:
                plain = float(digits)
            except ValueError:
                raise CalcError(f'Invalid numeric literal: "{token.text}"') from None
    scale: int = 10 ** abs(power)
    if power > 0:
        return plain * scale
    if power < 0:
        return plain / scale  # dividing rounds once; multiplying by 10**-n would round twice
    return plain


def _shift_exponent(d: Decimal, power: int) -> Decimal:
    """Multiply by a power of ten exactly, by adjusting the exponent instead of doing arithmetic."""
    sign, digits, exponent = d.as_tuple()
    if not isinstance(exponent, int):
        return d  # NaN or Infinity, which have string exponents
    return Decimal((sign, digits, exponent + power))


def _literal(number: Decimal | float | complex) -> str:
    """Source text that evaluates to exactly `number`."""
    if isinstance(number, Decimal):
        return f"{DECIMAL_NAME}('{number}')"  # str(Decimal) round-trips exactly
    if isinstance(number, float):
        return f"{FLOAT_NAME}('{number!r}')"  # as does repr(float), including 'inf'
    if isinstance(number, complex):
        return f'{number.imag!r}j'  # an imaginary literal, as Python reads one
    try:
        return str(number)
    except ValueError:
        return hex(number)  # over 4,300 digits: Python's parser only accepts these in hex


def has_double_factorial(source: str, settings: Settings) -> bool:
    """Whether `source` has "n!!" in it (outside strings): a factorial of a factorial, which can look like
    the double factorial."""
    try:
        tokens = tokenize(source, commas=settings.commas, suffixes=''.join(SUFFIX_TABLES[settings.suffixes]))
    except CalcError:
        return False
    return any(
        _is_factorial(tokens, index) and tokens[index - 1].text == '!' and _is_factorial(tokens, index - 1)
        for index in range(1, len(tokens))
    )


def _is_mod_operator(tokens: list[Token], index: int) -> bool:
    """True when the "mod" at `index` is the modulo operator: an operand (or nothing) before it, and
    an operand after it. So "10 mod 3" is 10 % 3, while "pow(2, 10, mod=3)" keeps its keyword."""
    before, after = _neighbour(tokens, index, -1), _neighbour(tokens, index, 1)
    if after is None or (after.kind == 'op' and after.text not in '([{+-~'):
        return False
    if before is None:
        return True  # "mod 3" on its own, which gets the "%= 3" hint
    if before.kind == 'ident':
        return not keyword.iskeyword(before.text) or before.text in ('True', 'False', 'None')
    return before.kind in ('num', 'str') or before.text in ')]}'


def _is_factorial(tokens: list[Token], index: int) -> bool:
    """True when the token at `index` is a factorial "!": straight after a number, a name, a closing
    bracket or another factorial, and not followed by "=" (so "5!=3" is still "not equal")."""
    token = tokens[index]
    if token.kind != 'op' or token.text != '!' or index == 0:
        return False
    if index + 1 < len(tokens) and tokens[index + 1].text == '=':
        return False
    before = tokens[index - 1]
    if before.kind == 'num':
        return True
    if before.kind == 'ident':
        return not keyword.iskeyword(before.text) or before.text in ('True', 'False', 'None')
    return before.kind == 'op' and (before.text in ')]}' or _is_factorial(tokens, index - 1))


def _operand_start(tokens: list[Token], index: int) -> int | None:
    """The index of the first token of the operand that ends at `index`: "x", "f(2)", "a.b[1]", "(1+2)",
    "3!". None if the brackets don't match."""
    while True:
        token = tokens[index]
        if token.kind == 'op' and token.text == '!':  # an earlier factorial: "3!!"
            index -= 1
            continue
        if token.kind == 'op' and token.text in ')]}':
            opener = _matching_opener(tokens, index)
            if opener is None:
                return None
            before = tokens[opener - 1] if opener > 0 else None
            called = before is not None and before.kind == 'ident' and not keyword.iskeyword(before.text)
            if before is not None and (called or before.kind == 'str' or before.text in ')]}'):
                index = opener - 1  # a call or subscript belongs with what it's applied to
                continue
            start = opener
        else:
            start = index
        if start >= 2 and tokens[start - 1].kind == 'op' and tokens[start - 1].text == '.':
            index = start - 2  # an attribute: "math.pi"
            continue
        return start


def _matching_opener(tokens: list[Token], index: int) -> int | None:
    depth = 0
    for i in range(index, -1, -1):
        token = tokens[i]
        if token.kind != 'op':
            continue
        if token.text in ')]}':
            depth += 1
        elif token.text in '([{':
            depth -= 1
            if depth == 0:
                return i
    return None


def _neighbour(tokens: list[Token], index: int, step: int) -> Token | None:
    """The nearest token before (step -1) or after (step 1) `index` that isn't whitespace."""
    index += step
    while 0 <= index < len(tokens):
        if not tokens[index].text.isspace():
            return tokens[index]
        index += step
    return None
