"""WinAPI helpers that keep the overlay locked to the desktop layer."""

from __future__ import annotations

import ctypes
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND
user32.FindWindowExW.argtypes = [
    wintypes.HWND,
    wintypes.HWND,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
]
user32.FindWindowExW.restype = wintypes.HWND
user32.SendMessageTimeoutW.argtypes = [
    wintypes.HWND,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
    wintypes.UINT,
    wintypes.UINT,
    ctypes.POINTER(wintypes.DWORD),
]
user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t
user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetWindow.restype = wintypes.HWND
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL
user32.SetWindowPos.argtypes = [
    wintypes.HWND,
    wintypes.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
]
user32.SetWindowPos.restype = wintypes.BOOL
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.AttachThreadInput.restype = wintypes.BOOL
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.BringWindowToTop.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL

_GWL_EXSTYLE = -20
_GWLP_HWNDPARENT = -8
_GW_OWNER = 4
_HWND_BOTTOM = 1
_SW_POS_FLAGS = 0x0001 | 0x0002 | 0x0010 | 0x0200  # NOSIZE|NOMOVE|NOACTIVATE|NOOWNERZORDER
_SW_RESTORE = 9

_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_TRANSPARENT = 0x00000020
_WS_EX_TOPMOST = 0x00000008
_WS_EX_NOACTIVATE = 0x08000000
_WS_EX_LAYERED = 0x00080000

if hasattr(user32, "GetWindowLongPtrW"):
    _get_long = user32.GetWindowLongPtrW
    _set_long = user32.SetWindowLongPtrW
else:  # pragma: no cover - 32-bit Python fallback
    _get_long = user32.GetWindowLongW
    _set_long = user32.SetWindowLongW
_get_long.argtypes = [wintypes.HWND, ctypes.c_int]
_get_long.restype = ctypes.c_ssize_t
_set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
_set_long.restype = ctypes.c_ssize_t


def wallpaper_workerw() -> int | None:
    """Return the WorkerW that hosts the wallpaper (behind desktop icons)."""
    progman = user32.FindWindowW("Progman", None)
    if not progman:
        return None

    result = wintypes.DWORD()
    # 0x052C asks Explorer to spawn the wallpaper WorkerW.
    user32.SendMessageTimeoutW(
        progman, 0x052C, 0, 0, 0x0002, 1000, ctypes.byref(result)
    )

    found: list[int] = []

    def callback(hwnd: int, _lparam: int) -> bool:
        if not hwnd:
            return True
        defview = user32.FindWindowExW(hwnd, None, "SHELLDLL_DefView", None)
        if defview:
            wall = user32.FindWindowExW(None, hwnd, "WorkerW", None)
            found.append(int(wall or hwnd))
            return False
        return True

    user32.EnumWindows(WNDENUMPROC(callback), 0)
    return found[0] if found else int(progman)


def set_owner(hwnd: int, target: int) -> None:
    """Give WorkerW ownership without making the window a child.

    A direct SetParent() to WorkerW breaks per-pixel alpha for Qt layered
    windows, while ownership keeps translucency and avoids Win+D minimization.
    """
    _set_long(hwnd, _GWLP_HWNDPARENT, target)


def owner_of(hwnd: int) -> int:
    return int(user32.GetWindow(hwnd, _GW_OWNER) or 0)


def is_window(hwnd: int) -> bool:
    return bool(hwnd and user32.IsWindow(hwnd))


def send_to_bottom(hwnd: int) -> None:
    """Pin the window to the very bottom of the top-level z-order."""
    user32.SetWindowPos(hwnd, _HWND_BOTTOM, 0, 0, 0, 0, _SW_POS_FLAGS)


def add_ex_style(hwnd: int, style: int) -> None:
    _set_long(hwnd, _GWL_EXSTYLE, (_get_long(hwnd, _GWL_EXSTYLE) or 0) | style)


def remove_ex_style(hwnd: int, style: int) -> None:
    _set_long(hwnd, _GWL_EXSTYLE, (_get_long(hwnd, _GWL_EXSTYLE) or 0) & ~style)


def prepare_overlay_window(hwnd: int) -> None:
    """Hard rule: no topmost, no focus stealing, always a tool window."""
    remove_ex_style(hwnd, _WS_EX_TOPMOST)
    add_ex_style(hwnd, _WS_EX_TOOLWINDOW | _WS_EX_NOACTIVATE | _WS_EX_LAYERED)


def make_click_through(hwnd: int) -> None:
    """Empty overlay area lets clicks fall through to the desktop."""
    prepare_overlay_window(hwnd)
    add_ex_style(hwnd, _WS_EX_TRANSPARENT)


def prevent_activation(hwnd: int, enabled: bool = True) -> None:
    """Set/clear WS_EX_NOACTIVATE (temporarily cleared while editing notes)."""
    if enabled:
        add_ex_style(hwnd, _WS_EX_NOACTIVATE)
    else:
        remove_ex_style(hwnd, _WS_EX_NOACTIVATE)


def focus_window(hwnd: int) -> None:
    """Bring a window forward after an explicit user action."""
    foreground = int(user32.GetForegroundWindow() or 0)
    own_thread = ctypes.windll.kernel32.GetCurrentThreadId()
    foreground_thread = int(user32.GetWindowThreadProcessId(foreground, None) or 0)
    attached = bool(
        foreground_thread
        and foreground_thread != own_thread
        and user32.AttachThreadInput(own_thread, foreground_thread, True)
    )
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(own_thread, foreground_thread, False)


def visible_windows() -> list[int]:
    """Top-level windows that can be meaningfully focused."""
    found: list[int] = []

    def callback(hwnd: int, _lparam: int) -> bool:
        hwnd = int(hwnd)
        if (
            hwnd
            and user32.IsWindowVisible(hwnd)
            and user32.GetWindowTextLengthW(hwnd) > 0
            and not (int(_get_long(hwnd, _GWL_EXSTYLE) or 0) & _WS_EX_TOOLWINDOW)
        ):
            found.append(hwnd)
        return True

    user32.EnumWindows(WNDENUMPROC(callback), 0)
    return found


def window_process_id(hwnd: int) -> int:
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def window_title(hwnd: int) -> str:
    length = int(user32.GetWindowTextLengthW(hwnd) or 0)
    if length <= 0:
        return ""
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return str(buffer.value)


def restore_and_focus(hwnd: int) -> bool:
    """Restore a minimized target and focus it (never the overlay itself)."""
    if not is_window(hwnd):
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, _SW_RESTORE)
    focus_window(hwnd)
    return int(user32.GetForegroundWindow() or 0) == int(hwnd)


# Backwards-compatible aliases used by earlier code/tests.
push_to_bottom = send_to_bottom
place_after = lambda hwnd, after: user32.SetWindowPos(
    hwnd, after, 0, 0, 0, 0, _SW_POS_FLAGS
)
window_above = lambda hwnd: int(user32.GetWindow(hwnd, 3) or 0)
taskbar_hwnd = lambda: int(user32.FindWindowW("Shell_TrayWnd", None) or 0)
