import pytest

from calc.errors import CalcError
from calc.modes.calc.tokenizer import Token, missing_closers, tokenize


def kinds(source: str, **options: object) -> list[tuple[str, str]]:
    return [(t.kind, t.text) for t in tokenize(source, **options) if not t.text.isspace()]  # type: ignore[arg-type]


def test_joining_tokens_reproduces_the_source_without_its_comment() -> None:
    source = 'max(1, x) + "a # b" * 2  # note'
    assert ''.join(t.text for t in tokenize(source)) == 'max(1, x) + "a # b" * 2  '


def test_strings_are_single_tokens() -> None:
    assert kinds('"5k" + \'1,2\'') == [('str', '"5k"'), ('op', '+'), ('str', "'1,2'")]


def test_identifiers_with_digits_are_not_numbers() -> None:
    assert kinds('log10(x2)') == [('ident', 'log10'), ('op', '('), ('ident', 'x2'), ('op', ')')]


@pytest.mark.parametrize(
    ('source', 'suffix'),
    [('5k', 'k'), ('5', ''), ('50%', '%'), ('2.2u', 'u'), ('1E', 'E'), ('1E5', ''), ('3%+1', '%'), ('10%3', '')],
)
def test_suffixes(source: str, suffix: str) -> None:
    token = tokenize(source, suffixes='kKmMEu')[0]
    assert token.kind == 'num'
    assert token.suffix == suffix


def test_only_the_given_suffix_letters_count() -> None:
    with pytest.raises(CalcError, match='Invalid numeric literal: "5G"'):
        tokenize('5G', suffixes='kmb')
    assert tokenize('5G', suffixes='G')[0].suffix == 'G'


def test_digits_drop_the_suffix_and_grouping_commas() -> None:
    token = tokenize('1,234.5k', commas=True, suffixes='k')[0]
    assert token == Token('num', '1,234.5k', 0, 8, 'k')
    assert token.digits == '1234.5'


def test_commas_group_only_outside_calls_and_subscripts() -> None:
    assert kinds('f(1,000)', commas=True)[2:5] == [('num', '1'), ('op', ','), ('num', '000')]
    assert kinds('(1,000)', commas=True)[1] == ('num', '1,000')
    assert kinds('x[1,000]', commas=True)[2:5] == [('num', '1'), ('op', ','), ('num', '000')]


@pytest.mark.parametrize(
    ('source', 'commas', 'message'),
    [
        ('1,000', False, 'enter "commas on"'),  # looks like digit grouping
        ('1, 2', False, 'would make a tuple'),  # doesn't: commas on wouldn't help
        ('1,23', True, 'exactly 3 digits'),
        ('x, y', True, 'would make a tuple'),
        ('a, b = 1, 2', False, 'would make a tuple'),
    ],
)
def test_top_level_commas(source: str, commas: bool, message: str) -> None:
    with pytest.raises(CalcError, match=message):
        tokenize(source, commas=commas)


@pytest.mark.parametrize('commas', [False, True])
def test_lambda_parameters_are_separated_by_commas(commas: bool) -> None:
    # used to be refused as a comma outside brackets
    texts = [t.text for t in tokenize('lambda x, y=1, *z: (x, y)', commas=commas)]
    assert texts.count(',') == 3
    assert [t.text for t in tokenize('lambda a: lambda b, c: a', commas=commas)].count(',') == 1
    with pytest.raises(CalcError):
        tokenize('lambda x: x, 5', commas=commas)  # the body isn't a parameter list


def test_commas_on_after_keywords_group_digits() -> None:
    # a bracket after a keyword is a grouping bracket, not a call: "in [1,000]" used to be [1, 0]
    for source in ('1000 in [1,000, 2,000]', 'not (1,000)', 'x if y else [1,000]'):
        assert ('num', '1,000') in kinds(source, commas=True), source
    assert ('num', '1,000') not in kinds('type(1,000)', commas=True)  # soft keywords are names


def test_names_can_use_any_script() -> None:
    assert kinds('é1 + π') == [('ident', 'é1'), ('op', '+'), ('ident', 'π')]


def test_triple_quoted_strings_are_one_token() -> None:
    assert kinds("'''it's''' + 1")[0] == ('str', "'''it's'''")


@pytest.mark.parametrize('source', ['1.2.3', '5k5', '0x1G', '0o17', '0b102', '0x1F.5', '1_000_', '1abc', '5µs'])
def test_malformed_numbers(source: str) -> None:
    with pytest.raises(CalcError, match=f'Invalid numeric literal: "{source}"'):
        tokenize(source, suffixes='kµ')


@pytest.mark.parametrize(
    ('source', 'closers'),
    [('(1+2', ')'), ('[(1', ')]'), ('{1: [2', ']}'), ('(1)', ''), ('(1]', ''), ('"("', ''), ('f(# (', ')')],
)
def test_missing_closers(source: str, closers: str) -> None:
    assert missing_closers(tokenize(source)) == closers


@pytest.mark.parametrize('source', ['0x1F', '0XFF', '0b1010', '0B11', '0xff_ff', '0b1_0'])
def test_hex_and_binary_literals(source: str) -> None:
    tokens = tokenize(source, suffixes='kmEb')
    assert len(tokens) == 1
    assert tokens[0].kind == 'num' and tokens[0].prefixed and tokens[0].suffix == ''
