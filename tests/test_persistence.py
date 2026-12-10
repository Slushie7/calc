import json
from pathlib import Path

import pytest
from helpers import FakeClipboard, run

from calc.app import App
from calc.persistence import SettingsStore, data_directory
from calc.settings import SETTINGS, Settings


@pytest.fixture
def store(tmp_path: Path) -> SettingsStore:
    return SettingsStore(tmp_path / 'calc' / 'settings.json')


def saved(store: SettingsStore) -> dict[str, str]:
    data = json.loads(store.path.read_text(encoding='utf-8'))
    assert data['version'] == 1
    settings = data['settings']
    assert isinstance(settings, dict)
    return settings


def test_the_data_directory_is_under_appdata(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv('APPDATA', str(tmp_path))
    assert data_directory() == tmp_path / 'calc'
    assert SettingsStore.default().path == tmp_path / 'calc' / 'settings.json'


def test_save_and_load_round_trip(store: SettingsStore) -> None:
    original = Settings(
        clipboard=False,
        debug=True,
        commas=True,
        decimal=False,
        precision=50,
        display_format='hex',
        pad=8,
        suffixes='financial',
    )
    store.save(original)
    loaded = Settings()
    assert store.load(loaded) == []
    assert loaded == original


def test_the_file_holds_what_you_would_type(store: SettingsStore) -> None:
    store.save(Settings(precision=50, display_format='bin', pad=8))
    assert saved(store) == {
        'clipboard': 'on',
        'debug': 'off',
        'commas': 'off',
        'decimal': 'on',
        'prec': '50',
        'format': 'bin 8',
        'suffix': 'metric',
        'places': 'off',
        'width': 'off',
        'undolimit': '50',
        'preview': 'on',
        'clock': '12',
        'autosave': 'off',
        'sumstats': 'off',
    }


def test_every_setting_round_trips_through_its_text() -> None:
    for setting in SETTINGS:
        settings = Settings(precision=7, display_format='hex', pad=3, suffixes='financial', commas=True)
        text = setting.show(settings)
        copy = Settings()
        setting.change(copy, text)
        assert setting.show(copy) == text


def test_missing_file_is_fine(store: SettingsStore) -> None:
    settings = Settings()
    assert store.load(settings) == []
    assert settings == Settings()


def test_damaged_file_keeps_the_defaults(store: SettingsStore) -> None:
    store.path.parent.mkdir(parents=True)
    store.path.write_text('{not json', encoding='utf-8')
    settings = Settings()
    warnings = store.load(settings)
    assert len(warnings) == 1 and 'damaged' in warnings[0]
    assert settings == Settings()


def test_bad_values_are_skipped_individually(store: SettingsStore) -> None:
    store.path.parent.mkdir(parents=True)
    data = {'version': 1, 'settings': {'prec': 'lots', 'commas': 'on', 'format': 5, 'unknown': 'x'}}
    store.path.write_text(json.dumps(data), encoding='utf-8')
    settings = Settings()
    warnings = store.load(settings)
    assert settings.commas is True  # the good value is used
    assert settings.precision == 28 and settings.display_format == 'default'
    assert len(warnings) == 2
    assert any('"prec"' in warning for warning in warnings) and any('"format"' in warning for warning in warnings)


def test_no_temporary_file_is_left_behind(store: SettingsStore) -> None:
    store.save(Settings())
    assert [path.name for path in store.path.parent.iterdir()] == ['settings.json']


def test_clear(store: SettingsStore) -> None:
    store.save(Settings())
    store.clear()
    assert not store.path.exists()
    store.clear()  # already gone: no error


# ----------------------------------------------------------------------------------------------
# Through the app
# ----------------------------------------------------------------------------------------------


def test_changes_are_saved_immediately(store: SettingsStore, capsys: pytest.CaptureFixture[str]) -> None:
    app = App(Settings(), copier=FakeClipboard(), store=store)
    run(app, capsys, 'prec 40', 'fuses', 'commas on')  # from any mode
    assert saved(store)['prec'] == '40'
    assert saved(store)['commas'] == 'on'
    fresh = Settings()
    store.load(fresh)
    assert fresh.precision == 40 and fresh.commas


def test_queries_and_bad_values_dont_save(store: SettingsStore, capsys: pytest.CaptureFixture[str]) -> None:
    app = App(Settings(), copier=FakeClipboard(), store=store)
    run(app, capsys, 'prec', 'prec 0')
    assert not store.path.exists()


def test_reset_deletes_the_file(store: SettingsStore, capsys: pytest.CaptureFixture[str]) -> None:
    app = App(Settings(), copier=FakeClipboard(), store=store)
    run(app, capsys, 'prec 40')
    assert store.path.exists()
    run(app, capsys, 'settings reset', 'y')  # (it asks first since 2.5)
    assert not store.path.exists()
    assert app.settings == Settings()


def test_save_failure_is_reported(store: SettingsStore, capsys: pytest.CaptureFixture[str]) -> None:
    store.path.parent.mkdir(parents=True)
    store.path.mkdir()  # a directory where the file should be: writing fails
    app = App(Settings(), copier=FakeClipboard(), store=store)
    out = run(app, capsys, 'prec 40')
    assert 'Precision is now 40' in out
    assert 'could not save settings' in out


def test_settings_list_says_where_they_are_saved(store: SettingsStore, capsys: pytest.CaptureFixture[str]) -> None:
    app = App(Settings(), copier=FakeClipboard(), store=store)
    assert 'saved automatically' in run(app, capsys, 'settings')


def test_a_byte_order_mark_is_fine(store: SettingsStore) -> None:
    store.path.parent.mkdir(parents=True)
    store.path.write_text('{"version": 1, "settings": {"prec": "40"}}', encoding='utf-8-sig')
    settings = Settings()
    assert store.load(settings) == []
    assert settings.precision == 40


@pytest.mark.parametrize('value', ['', ' ', 5, [], None, {}, 'nonsense', '[' * 50], ids=repr)
@pytest.mark.parametrize('setting', [setting.name for setting in SETTINGS])
def test_any_bad_value_is_a_warning_never_a_crash(store: SettingsStore, setting: str, value: object) -> None:
    # {"format": ""} used to raise IndexError out of main(), so the app couldn't start at all
    store.path.parent.mkdir(parents=True)
    store.path.write_text(json.dumps({'version': 1, 'settings': {setting: value}}), encoding='utf-8')
    settings = Settings()
    warnings = store.load(settings)
    assert len(warnings) == 1 and f'"{setting}"' in warnings[0]
    assert settings == Settings()  # the default is kept


def test_deeply_nested_brackets_are_a_damaged_file(store: SettingsStore) -> None:
    store.path.parent.mkdir(parents=True)
    store.path.write_text('[' * 100_000, encoding='utf-8')  # json raises RecursionError for this
    assert 'damaged' in store.load(Settings())[0]


def test_an_unexpected_failure_while_loading_still_starts_the_app(monkeypatch: pytest.MonkeyPatch) -> None:
    from calc import app as app_module

    def broken_load(self: SettingsStore, settings: Settings) -> list[str]:
        settings.precision = 5
        raise RuntimeError('boom')

    started: list[tuple[Settings, list[str]]] = []

    def fake_run(self: App, reader: object = None, startup_warnings: list[str] = ()) -> None:  # type: ignore[assignment]
        started.append((self.settings, list(startup_warnings)))

    monkeypatch.setattr(SettingsStore, 'load', broken_load)
    monkeypatch.setattr(App, 'run', fake_run)
    assert app_module.main([]) == 0
    ((settings, warnings),) = started
    assert settings == Settings() and 'RuntimeError: boom' in warnings[0]
