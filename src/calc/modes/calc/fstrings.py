"""Rewriting the expressions inside f-strings, so f"{0.1 + 0.2}" uses Decimals like the rest of a line.

The tokenizer passes strings through untouched, so without this the replacement fields of an
f-string would be evaluated with plain floats. This finds each field ("{expression!r:spec}"),
hands the expression to a rewrite function, and puts the f-string back together.

Anything this can't parse is left exactly as typed, for Python to evaluate or report.
"""

from collections.abc import Callable
from typing import Final

# rewrite(expression): the expression rewritten for eval
type Rewrite = Callable[[str], str]

_INTEGER_TYPES: Final = frozenset('bcdoxX')  # presentation types Decimal doesn't support


class _Unparsable(Exception):
    pass


def is_fstring_prefix(prefix: str) -> bool:
    """True for the letters before a string that make it an f-string: f, rf, fr, in any case."""
    return prefix.lower() in ('f', 'rf', 'fr')


def rewrite_fstring(literal: str, rewrite: Rewrite, index_name: str) -> str:
    """`literal` is the quoted part of an f-string, without its prefix: '...', "...", or triple-quoted.

    index_name: a function that turns a whole Decimal into an int. A field with an integer
    presentation type ("{255:x}") is passed through it, since Decimal can't format as hex.
    """
    quote = literal[:3] if literal[:3] in ("'''", '"""') else literal[:1]
    if len(literal) < 2 * len(quote) or not literal.endswith(quote):
        return literal
    body = literal[len(quote) : -len(quote)]
    try:
        parts = _Parser(body, rewrite, index_name).parse()
    except _Unparsable:
        return literal
    return quote + parts + quote


class _Parser:
    def __init__(self, body: str, rewrite: Rewrite, index_name: str) -> None:
        self.body = body
        self.rewrite = rewrite
        self.index_name = index_name

    def parse(self) -> str:
        body, out, i = self.body, [], 0
        while i < len(body):
            pair = body[i : i + 2]
            if pair in ('{{', '}}'):
                out.append(pair)
                i += 2
            elif body[i] == '{':
                text, i = self.field(i)
                out.append(text)
            elif body[i] == '}':
                raise _Unparsable  # a single "}" is an error for Python to report
            else:
                out.append(body[i])
                i += 1
        return ''.join(out)

    def field(self, start: int) -> tuple[str, int]:
        """The replacement field starting at body[start] == "{", rewritten, and the index after it."""
        body = self.body
        end = self._expression_end(start + 1)
        expression = body[start + 1 : end]
        if not expression.strip():
            raise _Unparsable

        debug_text = ''  # "{x = }" shows "x = " before the value
        if body[end] == '=':
            end += 1
            while end < len(body) and body[end].isspace():
                end += 1
            debug_text = body[start + 1 : end].replace('{', '{{').replace('}', '}}')

        conversion = ''
        if body[end : end + 1] == '!':
            conversion = body[end : end + 2]
            end += 2
            while end < len(body) and body[end].isspace():
                end += 1

        spec: str | None = None
        if end < len(body) and body[end] == ':':
            spec, end = self._spec(end + 1)

        if end >= len(body) or body[end] != '}':
            raise _Unparsable
        rewritten = self.rewrite(expression)
        if spec is not None and spec[-1:] in _INTEGER_TYPES:
            rewritten = f'{self.index_name}({rewritten})'
        if debug_text and not conversion and spec is None:
            conversion = '!r'  # what Python shows for "{x=}"
        spec_text = '' if spec is None else ':' + spec
        return f'{debug_text}{{{rewritten}{conversion}{spec_text}}}', end + 1

    def _expression_end(self, i: int) -> int:
        """Where the expression starting at body[i] ends: at "=" (the debugging kind), a conversion ("!r"), ":" or
        "}". A "!" that isn't a conversion is a factorial ("{5!}"), which the rewrite handles."""
        body, depth = self.body, 0
        while i < len(body):
            char = body[i]
            if char in '\'"':
                i = self._string_end(i)
                continue
            if char in '([{':
                depth += 1
            elif char in ')]}':
                if depth == 0:
                    if char == '}':
                        return i
                    raise _Unparsable
                depth -= 1
            elif depth == 0:
                following = body[i + 1 : i + 2]
                if char == '!' and self._is_conversion(i):
                    return i
                if char == ':':
                    return i
                if char == '=' and following != '=' and body[i - 1 : i] not in ('=', '!', '<', '>'):
                    if body[i + 1 :].lstrip()[:1] in ('}', '!', ':'):
                        return i
            i += 1
        raise _Unparsable

    def _is_conversion(self, i: int) -> bool:
        """Whether the "!" at body[i] starts a conversion: "!r", "!s" or "!a", then ":" or "}" (after any spaces)."""
        body = self.body
        return body[i + 1 : i + 2] in ('r', 's', 'a') and body[i + 2 :].lstrip()[:1] in (':', '}')

    def _string_end(self, i: int) -> int:
        """The index just after the string literal starting at body[i]: '...', "...", or triple-quoted, with
        backslash escapes (a '\\"' doesn't end it)."""
        body = self.body
        quote = body[i : i + 3] if body[i : i + 3] in ("'''", '"""') else body[i]
        j = i + len(quote)
        while j < len(body):
            if body[j] == '\\':
                j += 2
                continue
            if body.startswith(quote, j):
                return j + len(quote)
            j += 1
        raise _Unparsable

    def _spec(self, i: int) -> tuple[str, int]:
        """A format spec starting at body[i], with any nested fields rewritten, and where it ends."""
        body, out = self.body, []
        while i < len(body) and body[i] != '}':
            if body[i] == '{':
                text, i = self.field(i)
                out.append(text)
            else:
                out.append(body[i])
                i += 1
        return ''.join(out), i
