"""Clipboard access, through the Windows clipboard API (Windows only).

calc used to run clip.exe, which has no way to receive text that isn't in the console's code page
except as UTF-16 with a byte-order mark, and it keeps that mark: every copied result started with
an invisible U+FEFF character, which Python then refused when the result was pasted back in.
Setting the clipboard directly avoids both problems, and starts no program at all.
"""

import sys
import time
from typing import Final

CF_UNICODETEXT: Final = 13  # the clipboard format for UTF-16 text
GMEM_MOVEABLE: Final = 0x0002
_OPEN_ATTEMPTS: Final = 10  # another program may have the clipboard open for a moment


class ClipboardError(Exception):
    """The text could not be put on the clipboard."""


def clipboard_bytes(text: str) -> bytes:
    """`text` as the clipboard stores it: UTF-16 (little-endian, no byte-order mark), ending in a NUL."""
    try:
        return text.encode('utf-16-le') + b'\x00\x00'
    except UnicodeError as error:  # e.g. a lone surrogate
        raise ClipboardError(f"the text can't be put on the clipboard ({error})") from error


if sys.platform == 'win32':
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL('user32', use_last_error=True)
    _kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)

    # Handles are pointer-sized, so every argument and result type is declared: ctypes would
    # otherwise truncate them to 32 bits.
    _kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    _kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    _kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    _kernel32.GlobalLock.restype = wintypes.LPVOID
    _kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    _kernel32.GlobalUnlock.restype = wintypes.BOOL
    _kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    _kernel32.GlobalFree.restype = wintypes.HGLOBAL
    _user32.OpenClipboard.argtypes = [wintypes.HWND]
    _user32.OpenClipboard.restype = wintypes.BOOL
    _user32.EmptyClipboard.argtypes = []
    _user32.EmptyClipboard.restype = wintypes.BOOL
    _user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    _user32.SetClipboardData.restype = wintypes.HANDLE
    _user32.CloseClipboard.argtypes = []
    _user32.CloseClipboard.restype = wintypes.BOOL

    def _failure(what: str) -> ClipboardError:
        return ClipboardError(f'{what} failed: {ctypes.WinError(ctypes.get_last_error()).strerror}')

    def _set_clipboard(data: bytes) -> None:
        memory = _kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not memory:
            raise _failure('GlobalAlloc')
        owned = False  # once SetClipboardData succeeds, the memory belongs to the clipboard
        try:
            pointer = _kernel32.GlobalLock(memory)
            if not pointer:
                raise _failure('GlobalLock')
            ctypes.memmove(pointer, data, len(data))
            _kernel32.GlobalUnlock(memory)

            for _ in range(_OPEN_ATTEMPTS):
                if _user32.OpenClipboard(None):
                    break
                time.sleep(0.02)
            else:
                raise _failure('OpenClipboard')
            try:
                if not _user32.EmptyClipboard():
                    raise _failure('EmptyClipboard')
                if not _user32.SetClipboardData(CF_UNICODETEXT, memory):
                    raise _failure('SetClipboardData')
                owned = True
            finally:
                _user32.CloseClipboard()
        finally:
            if not owned:
                _kernel32.GlobalFree(memory)

else:

    def _set_clipboard(data: bytes) -> None:
        raise ClipboardError('the clipboard is only supported on Windows')


def copy_text(text: str) -> None:
    """Replace the clipboard's contents with `text`. Raises ClipboardError on failure."""
    _set_clipboard(clipboard_bytes(text))
