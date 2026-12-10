"""Files kept between sessions: saved settings and the command history.

They live in %APPDATA%\\calc (e.g. C:\\Users\\Bryan\\AppData\\Roaming\\calc). Settings are stored
as the same text you would type to set them ("prec": "50", "format": "hex 8"), so loading them
goes through exactly the same validation as a command, and the file is easy to read and edit.
"""

import contextlib
import json
import os
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Final, Self

from .errors import CalcError
from .settings import SETTINGS, Setting, Settings

_FORMAT_VERSION: Final = 1


def data_directory() -> Path:
    """%APPDATA%\\calc on Windows; ~/.calc anywhere APPDATA isn't set."""
    appdata = os.environ.get('APPDATA')
    return Path(appdata) / 'calc' if appdata else Path.home() / '.calc'


def _shorten(text: str, limit: int = 40) -> str:
    return text if len(text) <= limit else text[: limit - 3] + '...'


class SettingsStore:
    """Reads and writes the settings file."""

    def __init__(self, path: Path) -> None:
        self.path = path

    @classmethod
    def default(cls) -> Self:
        return cls(data_directory() / 'settings.json')

    def load(self, settings: Settings) -> list[str]:
        """Apply the saved settings to `settings`. Returns a warning for anything that couldn't be used.

        A missing file is not a problem (nothing has been saved yet). A damaged file, or a value
        that's no longer valid, is reported and otherwise ignored, leaving the default in place.
        """
        try:
            text = self.path.read_text(encoding='utf-8-sig')  # Notepad may add a byte-order mark
        except FileNotFoundError:
            return []
        except OSError as error:
            return [f'Could not read the saved settings ({error.strerror or error}), so the defaults are in use']
        try:
            saved = json.loads(text)['settings']
            if not isinstance(saved, dict):
                raise TypeError
        except ValueError, KeyError, TypeError, RecursionError, MemoryError:
            # RecursionError: deeply nested brackets, which json can't parse
            return [f'The saved settings in {self.path} are damaged, so the defaults are in use']

        # The file may have been edited by hand, so each value is treated as untrusted: anything
        # at all that goes wrong applying one is reported, and that setting keeps its default.
        warnings = []
        for setting in SETTINGS:
            if setting.name not in saved:
                continue
            value = saved[setting.name]
            try:
                if not isinstance(value, str):
                    raise CalcError(f'expected text, not {_shorten(repr(value))}')
                setting.change(settings, value)
            except Exception as error:  # noqa: BLE001 - see above
                message = str(error) if isinstance(error, CalcError) else f'{type(error).__name__}: {error}'
                warnings.append(f'Ignored the saved value of "{setting.name}": {message}')
        return warnings

    def save(self, settings: Settings, changed: Iterable[Setting] | None = None) -> None:
        """Write the settings. Raises OSError if that's impossible.

        changed: the settings that just changed. Only those are written, over what the file says now, so two
        calculators open at once don't undo each other's changes ("prec 50" in one, then "places 2" in the
        other used to put prec back). None writes every setting.

        The file is written to a temporary name and then moved into place, so an interrupted save
        can't leave a half-written file behind.
        """
        values = {setting.name: setting.show(settings) for setting in SETTINGS}
        if changed is not None:
            saved = self._saved_values()
            saved.update({setting.name: values[setting.name] for setting in changed})
            values = saved
        data = {'version': _FORMAT_VERSION, 'settings': values}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + '.tmp')
        temporary.write_text(json.dumps(data, indent=4) + '\n', encoding='utf-8')
        os.replace(temporary, self.path)

    def _saved_values(self) -> dict[str, Any]:
        """The settings in the file as it is now; {} if there isn't one, or it's damaged."""
        try:
            saved = json.loads(self.path.read_text(encoding='utf-8-sig'))['settings']
        except OSError, ValueError, KeyError, TypeError, RecursionError, MemoryError:
            return {}
        return saved if isinstance(saved, dict) else {}

    def clear(self) -> None:
        """Forget the saved settings, so the defaults are used. Raises OSError if that's impossible."""
        with contextlib.suppress(FileNotFoundError):
            self.path.unlink()
