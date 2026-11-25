"""Windows named mutex that keeps Desktop Overlay to one instance."""

from __future__ import annotations

import ctypes
from ctypes import wintypes

ERROR_ALREADY_EXISTS = 183
_MUTEX_NAME = "Local\\DesktopOverlay.SingleInstance"
_handle: int | None = None


def acquire() -> bool:
    """Return False when another overlay instance already owns the mutex."""

    global _handle
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [
        ctypes.c_void_p,
        wintypes.BOOL,
        wintypes.LPCWSTR,
    ]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    handle = kernel32.CreateMutexW(None, False, _MUTEX_NAME)
    if not handle:
        # Failing open is safer than refusing to start for an unrelated reason.
        return True
    _handle = int(handle)
    return ctypes.get_last_error() != ERROR_ALREADY_EXISTS


def show_already_running() -> None:
    user32 = ctypes.windll.user32
    user32.MessageBoxW.argtypes = [
        wintypes.HWND,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.UINT,
    ]
    user32.MessageBoxW.restype = ctypes.c_int
    user32.MessageBoxW(
        None,
        "Desktop Overlay уже запущен.\n\nИконка приложения находится в системном трее.",
        "Desktop Overlay",
        0x00000040,  # MB_ICONINFORMATION
    )
