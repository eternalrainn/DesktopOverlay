"""Global hotkeys for Windows via RegisterHotKey and a Qt native filter."""

from __future__ import annotations

import ctypes
import logging
from ctypes import wintypes
from typing import Callable

from PyQt6.QtCore import QAbstractNativeEventFilter

WM_HOTKEY = 0x0312

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

# Application hotkey ids must stay inside 0x0000-0xBFFF on Windows.
_ID_BASE = 0xA000

_NAMED_KEYS = {
    "SPACE": 0x20,
    "TAB": 0x09,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "ENTER": 0x0D,
    "RETURN": 0x0D,
    "INSERT": 0x2D,
    "DELETE": 0x2E,
    "HOME": 0x24,
    "END": 0x23,
    "PAGEUP": 0x21,
    "PAGEDOWN": 0x22,
    "LEFT": 0x25,
    "UP": 0x26,
    "RIGHT": 0x27,
    "DOWN": 0x28,
    "`": 0xC0,
    "-": 0xBD,
    "=": 0xBB,
    ",": 0xBC,
    ".": 0xBE,
    "/": 0xBF,
    ";": 0xBA,
    "[": 0xDB,
    "]": 0xDD,
    "\\": 0xDC,
    "'": 0xDE,
}


class _POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class _MSG(ctypes.Structure):
    _fields_ = [
        ("hWnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", _POINT),
    ]


def _key_code(name: str) -> int | None:
    if len(name) == 1:
        if "A" <= name <= "Z" or "0" <= name <= "9":
            return ord(name)
        return _NAMED_KEYS.get(name)
    if name.startswith("F") and name[1:].isdigit():
        number = int(name[1:])
        if 1 <= number <= 24:
            return 0x70 + number - 1
    return _NAMED_KEYS.get(name)


def parse_sequence(sequence: str) -> tuple[int, int] | None:
    """Turn ``"Ctrl+Alt+O"`` into Win32 ``(modifiers, virtual_key)``.

    A modifier is mandatory: a global hotkey without one would swallow a plain
    key in every application.
    """

    tokens = [token.strip() for token in str(sequence or "").split("+")]
    tokens = [token for token in tokens if token]
    if not tokens:
        return None

    modifiers = 0
    key: int | None = None
    for token in tokens:
        name = token.upper()
        if name in ("CTRL", "CONTROL"):
            modifiers |= MOD_CONTROL
        elif name == "ALT":
            modifiers |= MOD_ALT
        elif name == "SHIFT":
            modifiers |= MOD_SHIFT
        elif name in ("WIN", "WINDOWS", "META", "SUPER"):
            modifiers |= MOD_WIN
        else:
            if key is not None:
                return None
            key = _key_code(name)
            if key is None:
                return None

    if modifiers == 0 or key is None:
        return None
    return modifiers, key


class HotkeyManager(QAbstractNativeEventFilter):
    """Registers global hotkeys and dispatches them to a callback."""

    def __init__(self, on_hotkey: Callable[[str], None]) -> None:
        super().__init__()
        self._on_hotkey = on_hotkey
        self._registered: dict[int, str] = {}
        self._next_id = _ID_BASE
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._user32.RegisterHotKey.argtypes = [
            wintypes.HWND,
            ctypes.c_int,
            wintypes.UINT,
            wintypes.UINT,
        ]
        self._user32.RegisterHotKey.restype = wintypes.BOOL
        self._user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        self._user32.UnregisterHotKey.restype = wintypes.BOOL

    def register(self, action: str, sequence: str) -> tuple[bool, str]:
        """Register one action; returns ``(ok, error)``."""

        parsed = parse_sequence(sequence)
        if parsed is None:
            return False, "неверный формат (нужен модификатор и клавиша)"
        modifiers, virtual_key = parsed
        hotkey_id = self._next_id
        self._next_id += 1
        if not self._user32.RegisterHotKey(
            None, hotkey_id, modifiers | MOD_NOREPEAT, virtual_key
        ):
            error = ctypes.get_last_error()
            return False, f"занято другой программой (код {error})"
        self._registered[hotkey_id] = action
        logging.info("Хоткей %s зарегистрирован для %s", sequence, action)
        return True, ""

    def unregister_all(self) -> None:
        for hotkey_id in list(self._registered):
            self._user32.UnregisterHotKey(None, hotkey_id)
        self._registered.clear()

    def close(self) -> None:
        self.unregister_all()

    def nativeEventFilter(self, event_type, message):  # noqa: N802
        try:
            name = bytes(event_type).decode("ascii", "ignore")
        except (TypeError, ValueError):
            name = ""
        if name in ("windows_generic_MSG", "windows_dispatcher_MSG"):
            msg = _MSG.from_address(int(message))
            if msg.message == WM_HOTKEY:
                action = self._registered.get(int(msg.wParam))
                if action is not None:
                    self._dispatch(action)
                    return True, 0
        return False, 0

    def _dispatch(self, action: str) -> None:
        try:
            self._on_hotkey(action)
        except Exception:
            logging.exception("Ошибка обработчика хоткея %s", action)
