from collections.abc import Iterator
from decimal import getcontext

import pytest
from helpers import FakeClipboard

from calc.app import App
from calc.modes.calc.engine import Evaluator
from calc.settings import DEFAULT_PRECISION, Settings


@pytest.fixture(autouse=True)
def _decimal_context_untouched() -> Iterator[None]:
    """Evaluation must use its own context; the global one should never change."""
    before = getcontext().prec
    yield
    assert getcontext().prec == before == DEFAULT_PRECISION


@pytest.fixture(autouse=True)
def _keep_out_of_appdata(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> None:
    """Nothing a test does may touch the real %APPDATA%\\calc (saved settings, variables, history):
    point it at an empty folder of its own."""
    monkeypatch.setenv('APPDATA', str(tmp_path_factory.mktemp('appdata')))


@pytest.fixture
def settings() -> Settings:
    return Settings(clipboard=False)


@pytest.fixture
def engine(settings: Settings) -> Evaluator:
    return Evaluator(settings)


@pytest.fixture
def clipboard() -> FakeClipboard:
    return FakeClipboard()


@pytest.fixture
def app(clipboard: FakeClipboard) -> App:
    return App(Settings(), copier=clipboard)
