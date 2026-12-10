import sys

import pytest

from calc.app import clean_input
from calc.clipboard import ClipboardError, clipboard_bytes, copy_text


def test_text_goes_to_the_clipboard_without_a_byte_order_mark() -> None:
    # clip.exe was given UTF-16 with a byte-order mark, and kept it: pasted results started with
    # an invisible U+FEFF, which Python refuses
    data = clipboard_bytes('21.28')
    assert data == '21.28'.encode('utf-16-le') + b'\x00\x00'
    assert not data.startswith((b'\xff\xfe', b'\xfe\xff'))


def test_any_character_can_be_copied() -> None:
    assert clipboard_bytes('5 Ω → 3 µA 🎉')[:-2].decode('utf-16-le') == '5 Ω → 3 µA 🎉'


def test_unencodable_text_is_a_clipboard_error() -> None:
    with pytest.raises(ClipboardError):
        clipboard_bytes('\ud800')  # a lone surrogate: not valid UTF-16


@pytest.mark.skipif(sys.platform == 'win32', reason='the real clipboard is used on Windows')
def test_other_systems_get_a_clear_error() -> None:
    with pytest.raises(ClipboardError, match='only supported on Windows'):
        copy_text('1')


@pytest.mark.parametrize(
    ('raw', 'expected'),
    [
        ('x=\ufeff21.28+9+1/60', 'x=21.28+9+1/60'),  # the line from the bug report
        ('\ufeff5', '5'),
        ('1\u200b000', '1000'),  # zero-width space
        ('5\u00a0ft to cm', '5 ft to cm'),  # no-break space, as copied from web pages
        ('2\u202f+\u20073', '2 + 3'),
        ("'\u200d'", "'\u200d'"),  # zero-width joiner (emoji sequences) is left alone
    ],
)
def test_invisible_characters_are_removed_from_input(raw: str, expected: str) -> None:
    assert clean_input(raw) == expected
