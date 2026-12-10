from dataclasses import fields

import pytest

from calc.errors import CalcError
from calc.settings import MAX_PRECISION, SETTINGS, Settings, find_setting, parse_toggle


@pytest.mark.parametrize('word', ['on', 'ON', 'true', 'yes', 'enable', 'enabled', '1'])
def test_toggle_on(word: str) -> None:
    assert parse_toggle(word) is True


@pytest.mark.parametrize('word', ['off', 'false', 'no', 'disable', 'disabled', '0'])
def test_toggle_off(word: str) -> None:
    assert parse_toggle(word) is False


def test_toggle_rejects_anything_else() -> None:
    # "debug maybe" used to be silently treated as a question
    with pytest.raises(CalcError, match='Expected "on" or "off"'):
        parse_toggle('maybe')


def test_every_setting_can_be_shown_and_changed() -> None:
    examples = {
        'clipboard': 'off',
        'debug': 'on',
        'commas': 'on',
        'decimal': 'off',
        'prec': '50',
        'format': 'hex 8',
        'suffix': 'financial',
        'places': '2',
        'width': '32',
        'undolimit': '10',
        'preview': 'off',
        'clock': '24',
        'autosave': 'on',
        'sumstats': 'on',
    }
    assert set(examples) == {s.name for s in SETTINGS}
    settings = Settings()
    for setting in SETTINGS:
        before = setting.show(settings)
        setting.change(settings, examples[setting.name])
        assert setting.show(settings) != before
        assert setting.describe_value(settings)


def test_every_settings_field_has_a_command() -> None:
    names = {field.name for field in fields(Settings)}
    covered = {'clipboard', 'debug', 'commas', 'decimal', 'precision', 'display_format', 'pad', 'suffixes'}
    covered |= {'places', 'places_fixed', 'width', 'undo', 'preview', 'twenty_four', 'autosave', 'sum_stats'}
    assert names == covered


@pytest.mark.parametrize(
    ('word', 'argument', 'message'),
    [
        ('prec', '0', 'between 1 and'),
        ('prec', str(MAX_PRECISION + 1), 'between 1 and'),
        ('prec', 'lots', 'not a valid number of digits'),
        ('format', 'octal', 'Unknown display format "octal"'),  # used to say "octal 0"
        ('format', 'bin -1', 'cannot be negative'),
        ('format', 'bin 8 9', 'Expected a format'),
        ('suffix', 'imperial', 'Unknown suffix set'),
    ],
)
def test_invalid_values(word: str, argument: str, message: str) -> None:
    setting = find_setting(word)
    assert setting is not None
    with pytest.raises(CalcError, match=message):
        setting.change(Settings(), argument)


def test_format_changes() -> None:
    settings = Settings()
    setting = find_setting('format')
    assert setting is not None
    setting.change(settings, 'BIN 8')
    assert (settings.display_format, settings.pad) == ('bin', 8)
    setting.change(settings, 'hex')  # padding goes back to none
    assert (settings.display_format, settings.pad) == ('hex', 0)
    assert setting.describe_value(settings) == 'hex'


def test_precision_accepts_commas() -> None:
    settings = Settings()
    setting = find_setting('precision')
    assert setting is not None
    setting.change(settings, '1,000')
    assert settings.precision == 1000


def test_eng_has_no_zero_padding() -> None:
    setting = find_setting('format')
    assert setting is not None
    with pytest.raises(CalcError, match='Zero-padding'):
        setting.change(Settings(), 'eng 8')
