"""Splits calc-mode input into tokens, so that numbers can be rewritten without touching strings or names.

Everything here is a pure function of its arguments (no settings are read), which keeps it easy
to test.
"""

import keyword
import re
from functools import cache
from typing import Final, Literal, NamedTuple

from ...errors import CalcError

type TokenKind = Literal['str', 'ident', 'num', 'op']


class Token(NamedTuple):
    kind: TokenKind
    text: str  # exactly as typed
    start: int
    end: int
    suffix: str = ''  # 'num' only: the scale suffix ("k", "%", ...), or '' for none

    @property
    def digits(self) -> str:
        """'num' only: the literal without its suffix or grouping commas, ready for Decimal()/float()/int(x, 0)."""
        return self.text[: len(self.text) - len(self.suffix)].replace(',', '')

    @property
    def prefixed(self) -> bool:
        """'num' only: a hex or binary literal."""
        return self.text[:2].lower() in ('0x', '0b')

    @property
    def imaginary(self) -> bool:
        """'num' only: an imaginary literal, "2j" or "1.5e3J", as Python writes them."""
        return not self.prefixed and self.text[-1:] in ('j', 'J')


# --------------------------------------------------------------------------------------------
# Patterns
# --------------------------------------------------------------------------------------------

# Assignment is matched against the *raw* input, so the variable name is the one the user typed.
# (?!=) keeps "==" out; "<=", ">=" and "!=" can't match because an identifier must be followed
# by optional whitespace and then "=". Names follow Python's rules, so "π = 3" works: a letter or
# underscore, then letters, digits and underscores, in any script.
_NAME: Final = r'[^\W\d]\w*'
ASSIGN_PAT: Final = re.compile(rf'^({_NAME})\s*=(?!=)\s*(.*)$', flags=re.DOTALL)  # ("x =" alone: no value given)

# Augmented assignment: "x += 5", "y **= 2", or, with no name, "-= 5" for the last result.
# Comparisons can't match: "<=", ">=", "!=" and "==" have no operator from this list before "=".
AUG_ASSIGN_PAT: Final = re.compile(rf'^(?:({_NAME})\s*)?(\*\*|//|<<|>>|[-+*/%@&|^])=(?!=)\s*(.*)$', flags=re.DOTALL)

# Triple-quoted strings first, so that """a""" isn't read as "" followed by "a" and "".
_STR_PAT: Final = re.compile(
    r"'''(?:[^'\\]|\\.|'(?!''))*'''|\"\"\"(?:[^\"\\]|\\.|\"(?!\"\"))*\"\"\""
    r"|'[^'\\]*(?:\\.[^'\\]*)*'|\"[^\"\\]*(?:\\.[^\"\\]*)*\"",
    flags=re.DOTALL,
)
_IDENT_PAT: Final = re.compile(_NAME)
_DOT_DIGIT_PAT: Final = re.compile(r'\.\d', flags=re.ASCII)
_NUMBER_RUN_PAT: Final = re.compile(r'[\w.]*')  # not ASCII-only, so "5µs" is quoted in full

# A numeric literal is either a hex/binary integer ("0x1F", "0b1010", with optional underscores
# as in Python), or an integer part (optionally comma-grouped), an optional fractional part (or a
# bare trailing ".", as in Python), an optional exponent, and an optional scale suffix. Hex
# digits are matched before suffixes are considered, so "0x1E" is 30 even in metric mode.
_PREFIXED: Final = r'0[xX](?:_?[0-9a-fA-F])+|0[bB](?:_?[01])+'
INT_PLAIN: Final = r'\d+(?:_\d+)*'
FRACTION: Final = r'\.\d+(?:_\d+)*'
_INT_GROUPED: Final = r'\d{1,3}(?:,\d{3})+'
_TRAILING_DOT: Final = r'\.(?:(?=[eE][+-]?\d)|(?![\w.]))'  # "5." and "5.e3", but not "5.real"
_EXPONENT: Final = r'(?:[eE][+-]?\d+)?'

# A suffix letter only counts when no other word character follows it, so "5kg" and "5mod 2"
# are reported as bad literals instead of being half-eaten.
#
# "%" is a suffix only when no operand follows it, so "3%+1" is a percentage while "10%3" and
# "10% 3" are both modulo.
_PERCENT: Final = r'%(?!\s*(?:[\w(\[]|\.\d))'

# opening brackets and their closers, for automatically closing unclosed brackets
BRACKET_PAIRS: Final = {'(': ')', '[': ']', '{': '}'}


# Python's imaginary literals ("2j", "1.5e3J"): without grouping commas or a scale suffix
_IMAGINARY: Final = rf'(?:{INT_PLAIN}(?:{FRACTION}|\.)?|{FRACTION}){_EXPONENT}[jJ](?!\w)'


@cache
def _number_pattern(commas: bool, suffixes: str) -> re.Pattern[str]:
    integer = f'(?:{_INT_GROUPED}|{INT_PLAIN})' if commas else INT_PLAIN
    mantissa = f'(?:{integer}(?:{FRACTION}|{_TRAILING_DOT})?|{FRACTION})'
    letters = f'[{re.escape(suffixes)}](?!\\w)|' if suffixes else ''
    decimal = f'{mantissa}{_EXPONENT}(?P<suffix>{letters}{_PERCENT})?'
    return re.compile(f'(?:{_PREFIXED})(?![.\\w])|{_IMAGINARY}|{decimal}', flags=re.ASCII)


# --------------------------------------------------------------------------------------------
# Tokenizing
# --------------------------------------------------------------------------------------------


_TRAILING_NAME_PAT: Final = re.compile(r'\w+$')


def _is_call_bracket(source: str, pos: int) -> bool:
    """True when the bracket at `pos` opens a call or subscript rather than a grouping.

    A '(' or '[' is a call/subscript when the preceding non-whitespace character could end an
    expression: an identifier/number character, a closing bracket, or a quote. A keyword can't end
    an expression, so the bracket in "1000 in [1,000, 2,000]" is a grouping one. (Soft keywords
    such as "type" and "_" are ordinary names here: "type(x)" is a call and "_[0]" a subscript.)
    """
    prefix = source[:pos].rstrip()
    if not prefix:
        return False
    last = prefix[-1]
    if last.isalnum() or last == '_':
        word = _TRAILING_NAME_PAT.search(prefix)
        return not (word and keyword.iskeyword(word.group()))
    return last in ')]"\''


def _check_number_boundary(source: str, match: re.Match[str]) -> None:
    """Reject literals the number pattern could only partly consume.

    Catches '1.2.3', '5k5', '0x1G', '0o17', '1,2345' and friends, which would otherwise fuse into a
    nonsense identifier and surface as a baffling NameError.
    """
    tail = source[match.end() :]
    head = tail[:1]
    if head.isalnum() or head == '_' or _DOT_DIGIT_PAT.match(tail):
        run = _NUMBER_RUN_PAT.match(tail)
        bad = match.group() + (run.group() if run else '')
        raise CalcError(f'Invalid numeric literal: "{bad}"')


_DIGIT_GROUP_PAT: Final = re.compile(r'\d,\d{3}(?!\d)', flags=re.ASCII)


def _comma_error(source: str, pos: int, commas: bool) -> CalcError:
    """The error for a comma outside brackets, with a hint that fits what it looks like."""
    shown = source.strip()
    looks_like_grouping = _DIGIT_GROUP_PAT.match(source, pos - 1) is not None
    if looks_like_grouping and not commas:
        return CalcError(f'Unexpected "," in "{shown}": enter "commas on" to use commas as digit separators')
    if commas and source[:pos].rstrip()[-1:].isdigit():
        return CalcError(f'Invalid comma grouping in "{shown}": each group after a comma must be exactly 3 digits')
    return CalcError(
        f'Unexpected "," in "{shown}": outside brackets, a comma would make a tuple, so put one in brackets: "(1, 2)"'
    )


def tokenize(source: str, *, commas: bool = False, suffixes: str = '') -> list[Token]:
    """Split `source` into string / identifier / number / operator tokens.

    commas:   whether commas group digits. Grouping is suppressed inside call and subscript
              brackets and in a lambda's parameters, so "log(1,234)" means log(1, 234) while
              "2*(1,000+5)" still groups. Outside brackets a comma is refused (unless it groups
              digits, or separates a lambda's parameters), so "1,000" with commas off can't
              silently become the tuple (1, 0).
    suffixes: the letters that may follow a number to scale it ("%" always may).

    Comments ('#' to the end of the line) are dropped. String literals are passed through
    untouched, which doubles as the escape hatch for exact literals: Decimal("1.2345...") keeps
    every digit because nothing inside the quotes is rewritten. Whitespace is kept (as 'op'
    tokens), so joining the tokens' text reproduces the source minus any comment.
    """
    grouped = _number_pattern(commas, suffixes)
    plain = _number_pattern(False, suffixes)
    tokens: list[Token] = []
    brackets: list[bool] = []  # one entry per open bracket; True means call/subscript
    lambdas: list[int] = []  # for each lambda whose parameters are being read: the bracket depth it's at
    pos = 0
    length = len(source)

    while pos < length:
        char = source[pos]

        if char == '#':
            break  # the rest of the line is a comment

        if m := _STR_PAT.match(source, pos):
            tokens.append(Token('str', m.group(), pos, m.end()))
            pos = m.end()
            continue

        if m := _IDENT_PAT.match(source, pos):
            tokens.append(Token('ident', m.group(), pos, m.end()))
            if m.group() == 'lambda':
                lambdas.append(len(brackets))
            pos = m.end()
            continue

        in_parameters = bool(lambdas) and lambdas[-1] == len(brackets)  # "lambda x, y=1: ..."
        separating = in_parameters or (brackets and brackets[-1])
        pattern = plain if separating or not commas else grouped
        if m := pattern.match(source, pos):
            _check_number_boundary(source, m)
            tokens.append(Token('num', m.group(), pos, m.end(), m.group('suffix') or ''))
            pos = m.end()
            continue

        if char in '([{':
            brackets.append(char != '{' and _is_call_bracket(source, pos))
        elif char in ')]}':
            if brackets:
                brackets.pop()
        elif char == ':' and in_parameters:
            lambdas.pop()
        elif char == ',' and not brackets and not in_parameters:
            # a comma outside every bracket can't be an argument separator
            raise _comma_error(source, pos, commas)

        tokens.append(Token('op', char, pos, pos + 1))
        pos += 1

    return tokens


def comment_start(source: str) -> int | None:
    """Where a "#" comment starts in `source` (outside any string), or None."""
    pos = 0
    while (pos := _next_hash_or_quote(source, pos)) < len(source):
        if source[pos] == '#':
            return pos
        m = _STR_PAT.match(source, pos)
        if m is None:
            return None  # an unterminated string: the rest is inside it
        pos = m.end()
    return None


def _next_hash_or_quote(source: str, pos: int) -> int:
    while pos < len(source) and source[pos] not in '#\'"':
        pos += 1
    return pos


def follows_dot(tokens: list[Token], index: int) -> bool:
    """True when the token at `index` comes straight after '.', i.e. it is an attribute name."""
    return index > 0 and tokens[index - 1].kind == 'op' and tokens[index - 1].text == '.'


def missing_closers(tokens: list[Token]) -> str:
    """The closing brackets needed to balance `tokens`, innermost first ('' when balanced).

    Mismatched brackets such as "(1]" are left for Python to report.
    """
    stack: list[str] = []
    for token in tokens:
        if token.kind != 'op':
            continue
        if token.text in BRACKET_PAIRS:
            stack.append(BRACKET_PAIRS[token.text])
        elif token.text in ')]}' and stack:
            stack.pop()
    return ''.join(reversed(stack))
