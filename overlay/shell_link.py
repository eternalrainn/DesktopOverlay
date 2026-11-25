"""Minimal .lnk resolver using IShellLinkW / IPersistFile (no pywin32)."""

from __future__ import annotations

import ctypes
import shlex
import uuid
from ctypes import wintypes
from pathlib import Path

HRESULT = ctypes.c_long
CLSID_SHELL_LINK = "{00021401-0000-0000-C000-000000000046}"
IID_SHELL_LINK_W = "{000214F9-0000-0000-C000-000000000046}"
IID_PERSIST_FILE = "{0000010B-0000-0000-C000-000000000046}"

_VT_QUERY_INTERFACE = 0
_VT_RELEASE = 2
_VT_GET_PATH = 3  # IShellLinkW
_VT_GET_ARGUMENTS = 10
_VT_LOAD = 5  # IPersistFile

_SLGP_RAWPATH = 0x4
_STGM_READ = 0
_MAX_PATH = 2048


class _Guid(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    def __init__(self, value: str) -> None:
        raw = uuid.UUID(value)
        super().__init__()
        self.Data1 = raw.time_low
        self.Data2 = raw.time_mid
        self.Data3 = raw.time_hi_version
        for index, byte in enumerate(raw.bytes[8:]):
            self.Data4[index] = byte


_CLSID = _Guid(CLSID_SHELL_LINK)
_IID_LINK = _Guid(IID_SHELL_LINK_W)
_IID_PERSIST = _Guid(IID_PERSIST_FILE)


def _call(ptr: ctypes.c_void_p, index: int, argtypes=(), *args) -> int:
    vtable = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p)).contents.value
    method = ctypes.cast(
        vtable + index * ctypes.sizeof(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
    ).contents.value
    function = ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, *argtypes)(method)
    return int(function(ptr, *args))


def resolve_shortcut(path: str) -> tuple[str, list[str]]:
    """Return (target_path, arguments) for a Windows shortcut, or ('', [])."""
    shortcut = str(Path(path))
    if not shortcut or not Path(shortcut).exists():
        return "", []

    ole = ctypes.WinDLL("ole32")
    com_initialized = False
    try:
        com_initialized = ole.CoInitialize(None) == 0
        ole.CoCreateInstance.argtypes = [
            ctypes.POINTER(_Guid),
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(_Guid),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        link = ctypes.c_void_p()
        hr = ole.CoCreateInstance(
            ctypes.byref(_CLSID), None, 1, ctypes.byref(_IID_LINK), ctypes.byref(link)
        )
        if hr < 0 or not link.value:
            return "", []

        persist = ctypes.c_void_p()
        try:
            _call(
                link,
                _VT_QUERY_INTERFACE,
                [ctypes.POINTER(_Guid), ctypes.POINTER(ctypes.c_void_p)],
                ctypes.byref(_IID_PERSIST),
                ctypes.byref(persist),
            )
            if not persist.value:
                return "", []
            _call(
                persist,
                _VT_LOAD,
                [wintypes.LPCWSTR, wintypes.DWORD],
                shortcut,
                _STGM_READ,
            )

            target_buffer = ctypes.create_unicode_buffer(_MAX_PATH)
            _call(
                link,
                _VT_GET_PATH,
                [
                    wintypes.LPWSTR,
                    ctypes.c_int,
                    ctypes.c_void_p,
                    wintypes.DWORD,
                ],
                target_buffer,
                _MAX_PATH,
                None,
                _SLGP_RAWPATH,
            )
            args_buffer = ctypes.create_unicode_buffer(_MAX_PATH)
            _call(
                link,
                _VT_GET_ARGUMENTS,
                [wintypes.LPWSTR, ctypes.c_int],
                args_buffer,
                _MAX_PATH,
            )
            target = target_buffer.value
            try:
                arguments = shlex.split(args_buffer.value)
            except ValueError:
                arguments = args_buffer.value.split()
            return target, arguments
        finally:
            if persist.value:
                _call(persist, _VT_RELEASE)
            _call(link, _VT_RELEASE)
    except (OSError, ValueError):
        return "", []
    finally:
        if com_initialized:
            ole.CoUninitialize()
