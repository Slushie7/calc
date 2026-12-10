"""Colouring calc-mode input (#57), with calc mode's own tokenizer."""

import builtins
import keyword
from typing import Final

from ... import lexing
from ...errors import CalcError
from ...lexing import Fragments
from ...settings import Settings
from .engine import Evaluator
from .rewrite import SUFFIX_TABLES
from .tokenizer import ASSIGN_PAT, AUG_ASSIGN_PAT, BRACKET_PAIRS, Token, follows_dot, tokenize

_BUILTIN_NAMES: Final = frozenset(dir(builtins))


def highlight_calc(text: str, engine: Evaluator, settings: Settings, command_words: frozenset[str]) -> Fragments:
    """Numbers, strings, your variables, names that aren't defined, and closing brackets with no
    opening one."""
    try:
        tokens = tokenize(text, commas=settings.commas, suffixes=''.join(SUFFIX_TABLES[settings.suffixes]))
    except CalcError:
        return lexing.plain(text)
    variables = set(engine.variables())
    known = set(engine.namespace) | _BUILTIN_NAMES | command_words | _bound_names(text, tokens)
    unmatched = _unmatched_closers(tokens)
    fragments: Fragments = []
    end = 0
    for index, token in enumerate(tokens):
        fragments.append((_style(tokens, index, variables, known, unmatched), token.text))
        end = token.end
    rest = text[end:]
    if rest:
        fragments.append((lexing.COMMENT if rest.lstrip().startswith('#') else '', rest))
    return lexing.merge(fragments)


_KIND_STYLES: Final = {'num': lexing.NUMBER, 'str': lexing.STRING}


def _style(tokens: list[Token], index: int, variables: set[str], known: set[str], unmatched: set[int]) -> str:
    token = tokens[index]
    if token.kind in _KIND_STYLES:
        return _KIND_STYLES[token.kind]
    if token.kind != 'ident':
        return lexing.ERROR if index in unmatched else ''
    if keyword.iskeyword(token.text):  # (not the soft keywords: "_" is the last result, "type" a function)
        return lexing.KEYWORD
    if follows_dot(tokens, index):
        return ''  # an attribute
    if token.text in variables:
        return lexing.NAME
    return '' if token.text in known or _is_keyword_argument(tokens, index) else lexing.UNKNOWN


def _bound_names(text: str, tokens: list[Token]) -> set[str]:
    """Names the line itself makes: an assignment's target, lambda parameters, comprehension variables."""
    bound: set[str] = set()
    if m := ASSIGN_PAT.match(text.strip()) or AUG_ASSIGN_PAT.match(text.strip()):
        if m.group(1):
            bound.add(m.group(1))
    collecting = False
    for token in tokens:
        if token.kind == 'ident' and token.text in ('lambda', 'for'):
            collecting = True
        elif collecting and token.text in ('in', ':'):
            collecting = False
        elif collecting and token.kind == 'ident':
            bound.add(token.text)
    return bound


def _is_keyword_argument(tokens: list[Token], index: int) -> bool:
    """ "mod" in "pow(2, 10, mod=3)": a name followed by "=" (not "==")."""
    rest = [token for token in tokens[index + 1 : index + 4] if not token.text.isspace()]
    return len(rest) >= 1 and rest[0].text == '=' and not (len(rest) >= 2 and rest[1].text == '=')


def _unmatched_closers(tokens: list[Token]) -> set[int]:
    """The indexes of closing brackets that close nothing, or the wrong kind of bracket."""
    stack: list[str] = []
    bad: set[int] = set()
    for index, token in enumerate(tokens):
        if token.kind != 'op':
            continue
        if token.text in BRACKET_PAIRS:
            stack.append(BRACKET_PAIRS[token.text])
        elif token.text in ')]}':
            if stack and stack[-1] == token.text:
                stack.pop()
            else:
                bad.add(index)
    return bad
