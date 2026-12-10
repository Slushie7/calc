from pathlib import Path

import pytest

pytest.importorskip('prompt_toolkit')

from prompt_toolkit.history import FileHistory

from calc.terminal import trim_history


def entries(path: Path) -> list[str]:
    return list(FileHistory(str(path)).load_history_strings())  # newest first


def test_history_is_trimmed_to_the_newest_entries(tmp_path: Path) -> None:
    path = tmp_path / 'history.txt'
    history = FileHistory(str(path))
    for i in range(30):
        history.store_string('two\nlines' if i == 25 else f'line {i}')
    trim_history(path, keep=10)
    kept = entries(path)
    assert len(kept) == 10
    assert kept[0] == 'line 29' and kept[-1] == 'line 20'
    assert 'two\nlines' in kept  # a pasted block stays one entry


def test_short_histories_are_left_alone(tmp_path: Path) -> None:
    path = tmp_path / 'history.txt'
    FileHistory(str(path)).store_string('1 + 1')
    before = path.read_bytes()
    trim_history(path, keep=10)
    assert path.read_bytes() == before


def test_a_missing_or_unreadable_history_is_ignored(tmp_path: Path) -> None:
    trim_history(tmp_path / 'nope.txt')
    (tmp_path / 'bad.txt').write_bytes(b'\xff\xfe\x00')
    trim_history(tmp_path / 'bad.txt')
