"""Helpers shared by the tests."""

from typing import Any

import pytest

from calc.app import App
from calc.clipboard import ClipboardError
from calc.modes.calc.engine import Evaluator, Value
from calc.style import strip_ansi


class FakeClipboard:
    """Stands in for the Windows clipboard: records what would have been copied."""

    def __init__(self) -> None:
        self.copies: list[str] = []
        self.fail = False

    def __call__(self, text: str) -> None:
        if self.fail:
            raise ClipboardError('clipboard unavailable')
        self.copies.append(text)


def value_of(engine: Evaluator, source: str) -> Any:
    """Evaluate `source` and return its value (None for blank lines and comments)."""
    outcome = engine.evaluate(source)
    if outcome is None:
        return None
    assert isinstance(outcome, Value), outcome
    return outcome.value


def run(app: App, capsys: pytest.CaptureFixture[str], *lines: str) -> str:
    """Feed lines to the app as if typed, and return everything printed, without colour codes."""
    capsys.readouterr()
    for line in lines:
        app.process(line)
    return strip_ansi(capsys.readouterr().out)


class ScriptedReader:
    """Stands in for the terminal: returns lines, raising any exceptions found among them. Records the
    text each prompt would have started with."""

    def __init__(self, *items: str | BaseException) -> None:
        self.items = list(items)
        self.defaults: list[str] = []

    def read(self, prompt: str, default: str = '') -> str:
        del prompt
        self.defaults.append(default)
        item = self.items.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item
