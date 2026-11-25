"""Per-application playback volume via WASAPI audio sessions.

SMTC on this Windows build has no volume member, so the media card controls
the audio session that belongs to the current SMTC source. When the source has
no session of its own (UWP apps, for example), the card falls back to the
device master volume. Session volume notifications are pushed by WASAPI so the
speaker icon reacts without waiting for the next poll.
"""

from __future__ import annotations

import ctypes
import itertools
import logging
import threading
import uuid
import weakref
from ctypes import wintypes
from typing import Any

import psutil
from PyQt6.QtCore import QObject, QTimer, Qt, pyqtSignal

log = logging.getLogger(__name__)

HRESULT = ctypes.c_long
CLSID_MM_DEVICE_ENUMERATOR = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"
IID_MM_DEVICE_ENUMERATOR = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"
IID_AUDIO_SESSION_MANAGER2 = "{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}"
IID_AUDIO_SESSION_CONTROL2 = "{BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D}"
IID_SIMPLE_AUDIO_VOLUME = "{87CE5498-68D6-44E5-9215-6DA47EF883D8}"
IID_AUDIO_ENDPOINT_VOLUME = "{5CDF2C82-841E-4546-9722-0CF74078229A}"

# Vtable slots verified against this machine's WASAPI implementation.
_VT_RELEASE = 2
_VT_QUERY_INTERFACE = 0
_VT_GET_DEFAULT_ENDPOINT = 4  # IMMDeviceEnumerator
_VT_DEVICE_ACTIVATE = 3  # IMMDevice (as implemented on this build)
_VT_SESSION_ENUMERATOR = 5  # IAudioSessionManager2
_VT_GET_COUNT = 3  # IAudioSessionEnumerator
_VT_GET_SESSION = 4
_VT_REGISTER_SESSION_NOTIFICATION = 10  # IAudioSessionControl
_VT_GET_SESSION_IDENTIFIER = 12  # IAudioSessionControl2
_VT_GET_PROCESS_ID = 14
_VT_SET_MASTER_VOLUME = 3  # ISimpleAudioVolume
_VT_GET_MASTER_VOLUME = 4
_VT_SET_MASTER_SCALAR = 7  # IAudioEndpointVolume
_VT_GET_MASTER_SCALAR = 9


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


_CLSID_ENUM = _Guid(CLSID_MM_DEVICE_ENUMERATOR)
_IID_ENUM = _Guid(IID_MM_DEVICE_ENUMERATOR)
_IID_MANAGER = _Guid(IID_AUDIO_SESSION_MANAGER2)
_IID_CONTROL2 = _Guid(IID_AUDIO_SESSION_CONTROL2)
_IID_VOLUME = _Guid(IID_SIMPLE_AUDIO_VOLUME)
_IID_ENDPOINT_VOLUME = _Guid(IID_AUDIO_ENDPOINT_VOLUME)


def _call(
    ptr: ctypes.c_void_p,
    index: int,
    argtypes=(),
    *args: Any,
    restype: Any = HRESULT,
) -> int:
    vtable = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p)).contents.value
    method = ctypes.cast(
        vtable + index * ctypes.sizeof(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
    ).contents.value
    function = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(method)
    return int(function(ptr, *args))


# --- IAudioSessionEvents ----------------------------------------------------
# WASAPI calls back into this small COM object whenever a session volume
# changes, which lets the media card update without waiting for the poll. The
# object is intentionally immortal: COM may still hold a reference after the
# owning PlayerVolume is gone, and freeing it would crash the process.

_E_NOINTERFACE = -2147467262
_E_POINTER = -2147467259
_IID_UNKNOWN_BYTES = bytes(_Guid("{00000000-0000-0000-C000-000000000046}"))
_IID_SESSION_EVENTS_BYTES = bytes(
    _Guid("{24918ACC-64B3-37C1-8CA9-74A66E9957A8}")
)
_EVENT_SLOTS: dict[int, dict[str, Any]] = {}
_EVENT_LOCK = threading.Lock()
_EVENT_SLOT_IDS = itertools.count(1)
_EVENT_STRUCTS: list["_SessionEvents"] = []

_QueryInterface = ctypes.WINFUNCTYPE(
    HRESULT, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p
)
_AddRef = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
_Release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
_OnDisplayName = ctypes.WINFUNCTYPE(
    HRESULT, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_void_p
)
_OnIconPath = ctypes.WINFUNCTYPE(
    HRESULT, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_void_p
)
_OnSimpleVolume = ctypes.WINFUNCTYPE(
    HRESULT, ctypes.c_void_p, ctypes.c_float, ctypes.c_int, ctypes.c_void_p
)
_OnChannelVolume = ctypes.WINFUNCTYPE(
    HRESULT,
    ctypes.c_void_p,
    ctypes.c_uint,
    ctypes.POINTER(ctypes.c_float),
    ctypes.c_uint,
    ctypes.c_void_p,
)
_OnGroupingParam = ctypes.WINFUNCTYPE(
    HRESULT, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p
)
_OnStateChanged = ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, ctypes.c_int)
_OnDisconnected = ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, ctypes.c_int)


class _SessionEventsVtbl(ctypes.Structure):
    _fields_ = [
        ("QueryInterface", _QueryInterface),
        ("AddRef", _AddRef),
        ("Release", _Release),
        ("OnDisplayNameChanged", _OnDisplayName),
        ("OnIconPathChanged", _OnIconPath),
        ("OnSimpleVolumeChanged", _OnSimpleVolume),
        ("OnChannelVolumeChanged", _OnChannelVolume),
        ("OnGroupingParamChanged", _OnGroupingParam),
        ("OnStateChanged", _OnStateChanged),
        ("OnSessionDisconnected", _OnDisconnected),
    ]


class _SessionEvents(ctypes.Structure):
    _fields_ = [
        ("vtbl", ctypes.POINTER(_SessionEventsVtbl)),
        ("slot", ctypes.c_ulonglong),
        ("refs", ctypes.c_ulong),
    ]


def _event_payload(slot: int) -> dict[str, Any] | None:
    with _EVENT_LOCK:
        return _EVENT_SLOTS.get(int(slot))


def _event_query_interface(this, iid_ptr, out_ptr) -> int:
    # COM calls this while setting up the callback; IUnknown must succeed or
    # the registration is accepted but notifications are never delivered.
    if not out_ptr:
        return _E_POINTER
    out = ctypes.cast(out_ptr, ctypes.POINTER(ctypes.c_void_p))
    out[0] = None
    if iid_ptr:
        iid = ctypes.cast(iid_ptr, ctypes.POINTER(_Guid)).contents
        if bytes(iid) in (_IID_UNKNOWN_BYTES, _IID_SESSION_EVENTS_BYTES):
            out[0] = this
            return 0
    return _E_NOINTERFACE


def _event_addref(_this) -> int:
    return 1


def _event_release(_this) -> int:
    # The Python object stays alive on purpose; see the comment above.
    return 0


def _event_display_name(_this, _name, _context) -> int:
    return 0


def _event_icon_path(_this, _path, _context) -> int:
    return 0


def _event_simple_volume(this, _volume, _mute, _context) -> int:
    events = ctypes.cast(
        this, ctypes.POINTER(_SessionEvents)
    ).contents
    payload = _event_payload(events.slot)
    if payload is None or not payload["alive"]:
        return 0
    player = payload["player"]()
    if player is not None:
        player.changed.emit()
    return 0


def _event_channel_volume(_this, _count, _volumes, _changed, _context) -> int:
    return 0


def _event_grouping_param(_this, _param, _context) -> int:
    return 0


def _event_state_changed(this, state) -> int:
    if int(state) == 2:  # AudioSessionStateExpired
        events = ctypes.cast(
            this, ctypes.POINTER(_SessionEvents)
        ).contents
        _retire_session(events)
    return 0


def _retire_session(events: "_SessionEvents") -> None:
    payload = _event_payload(events.slot)
    if payload is None:
        return
    payload["alive"] = False
    player = payload["player"]()
    if player is None:
        return
    with player._registry_lock:
        if player._registered.get(payload["key"]) == events.slot:
            player._registered.pop(payload["key"], None)
        control = payload.get("control")
        payload["control"] = None
        if control is not None:
            # Release from the main thread on the next poll: this callback
            # may run on a COM worker thread.
            player._stale.append(control)


def _event_disconnected(this, _reason) -> int:
    events = ctypes.cast(
        this, ctypes.POINTER(_SessionEvents)
    ).contents
    _retire_session(events)
    return 0


# Keep the ctypes callback thunks alive: a Structure field only stores the raw
# function pointer, so without these references Python could collect them and
# COM would call freed memory.
_EVENT_CALLBACKS = (
    _QueryInterface(_event_query_interface),
    _AddRef(_event_addref),
    _Release(_event_release),
    _OnDisplayName(_event_display_name),
    _OnIconPath(_event_icon_path),
    _OnSimpleVolume(_event_simple_volume),
    _OnChannelVolume(_event_channel_volume),
    _OnGroupingParam(_event_grouping_param),
    _OnStateChanged(_event_state_changed),
    _OnDisconnected(_event_disconnected),
)
_EVENT_VTBL = _SessionEventsVtbl(*_EVENT_CALLBACKS)
_EVENT_VTBL_PTR = ctypes.pointer(_EVENT_VTBL)


def _normalize(value: str) -> str:
    text = str(value or "").strip().casefold()
    if not text:
        return ""
    if "|" in text:
        text = text.rsplit("|", 1)[-1]
    if "%b" in text:
        text = text.split("%b", 1)[0]
    if text.startswith("shell:appsfolder\\"):
        text = text.rsplit("\\", 1)[-1]
    text = text.replace("\\", "/").rsplit("/", 1)[-1]
    return text.strip('" ')


def _score(source: str, session: dict[str, Any]) -> int:
    target = _normalize(source)
    if not target:
        return 0
    aumid = _normalize(session.get("aumid", ""))
    candidates = {
        value
        for value in (
            aumid,
            _normalize(session.get("process", "")),
            _normalize(session.get("executable", "")),
        )
        if value
    }
    if target in candidates:
        return 3
    stems = {value.rsplit(".", 1)[0] for value in candidates if "." in value}
    if target.rsplit(".", 1)[0] in stems:
        return 2
    if "!" in target and "!" in aumid:
        if target.split("!", 1)[0] == aumid.split("!", 1)[0]:
            return 2
    return 0


class PlayerVolume(QObject):
    """Read and change the audio session belonging to the playing app.

    ``changed`` is emitted from a WASAPI callback when a session volume moves;
    ``refresh`` is coalesced on the GUI thread so listeners can re-read the
    level immediately instead of waiting for the fallback poll.
    """

    changed = pyqtSignal()
    refresh = pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        self._com_initialized = False
        try:
            result = ctypes.windll.ole32.CoInitialize(None)
            self._com_initialized = result == 0
        except (AttributeError, OSError):
            pass
        self._ole = ctypes.WinDLL("ole32")
        self._ole.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        self._ole.CoCreateInstance.argtypes = [
            ctypes.POINTER(_Guid),
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(_Guid),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        self._registered: dict[str, int] = {}
        self._stale: list[ctypes.c_void_p] = []
        self._registry_lock = threading.Lock()
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(40)
        self._refresh_timer.timeout.connect(self.refresh)
        self.changed.connect(self._arm_refresh, Qt.ConnectionType.QueuedConnection)

    def _arm_refresh(self) -> None:
        self._refresh_timer.start()

    def _prune(self) -> None:
        with self._registry_lock:
            stale, self._stale = self._stale, []
        if stale:
            self._release(stale)

    def close(self) -> None:
        self._refresh_timer.stop()
        with self._registry_lock:
            self._registered.clear()
            stale, self._stale = self._stale, []
        with _EVENT_LOCK:
            payloads = list(_EVENT_SLOTS.values())
        for payload in payloads:
            owner = payload["player"]()
            if owner is self:
                payload["alive"] = False
                control = payload.get("control")
                payload["control"] = None
                if control is not None:
                    stale.append(control)
        if stale:
            self._release(stale)
        if self._com_initialized:
            self._ole.CoUninitialize()
            self._com_initialized = False

    def current(self, source: str) -> float | None:
        """Return 0.0..1.0 for the SMTC source, or None when unavailable."""
        if not source:
            return None
        sessions, pointers = self._sessions()
        try:
            matches = [
                session
                for session in sessions
                if _score(source, session) > 0 and session.get("volume") is not None
            ]
            if not matches:
                # Some apps (mostly UWP) play through a session that does not
                # carry their AUMID; show the device level instead so the
                # Windows volume keys are still reflected in the card.
                return self.master_volume()
            best = max(_score(source, session) for session in matches)
            levels = [
                float(session["volume"])
                for session in matches
                if _score(source, session) == best
            ]
            return max(levels) if levels else self.master_volume()
        finally:
            self._release(pointers)

    def set_volume(self, source: str, level: float | int) -> bool:
        """Set the source's audio session volume (0..100)."""
        if not source:
            return False
        value = max(0.0, min(1.0, float(level) / 100.0))
        sessions, pointers = self._sessions()
        try:
            matches = [
                session
                for session in sessions
                if _score(source, session) > 0 and session.get("speaker") is not None
            ]
            if not matches:
                return self.set_system_volume(level)
            for session in matches:
                _call(
                    session["speaker"],
                    _VT_SET_MASTER_VOLUME,
                    [ctypes.c_float, ctypes.c_void_p],
                    ctypes.c_float(value),
                    None,
                )
            return True
        finally:
            self._release(pointers)

    def master_volume(self) -> float | None:
        """Device master volume (0.0..1.0) used as a fallback for the card."""
        endpoint = self._endpoint_volume()
        if endpoint is None:
            return None
        try:
            value = ctypes.c_float()
            hr = _call(
                endpoint,
                _VT_GET_MASTER_SCALAR,
                [ctypes.POINTER(ctypes.c_float)],
                ctypes.byref(value),
            )
            return float(value.value) if hr >= 0 else None
        finally:
            self._release([endpoint])

    def set_system_volume(self, level: float | int) -> bool:
        """Set the device master volume (0..100)."""
        endpoint = self._endpoint_volume()
        if endpoint is None:
            return False
        value = max(0.0, min(1.0, float(level) / 100.0))
        try:
            hr = _call(
                endpoint,
                _VT_SET_MASTER_SCALAR,
                [ctypes.c_float, ctypes.c_void_p],
                ctypes.c_float(value),
                None,
            )
            return hr >= 0
        finally:
            self._release([endpoint])

    def _endpoint_volume(self) -> ctypes.c_void_p | None:
        enumerator = ctypes.c_void_p()
        hr = self._ole.CoCreateInstance(
            ctypes.byref(_CLSID_ENUM),
            None,
            1,
            ctypes.byref(_IID_ENUM),
            ctypes.byref(enumerator),
        )
        if hr < 0 or not enumerator.value:
            return None
        device = ctypes.c_void_p()
        hr = _call(
            enumerator,
            _VT_GET_DEFAULT_ENDPOINT,
            [wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)],
            0,
            1,
            ctypes.byref(device),
        )
        if hr < 0 or not device.value:
            self._release([enumerator])
            return None
        endpoint = ctypes.c_void_p()
        hr = _call(
            device,
            _VT_DEVICE_ACTIVATE,
            [
                ctypes.POINTER(_Guid),
                wintypes.DWORD,
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_void_p),
            ],
            ctypes.byref(_IID_ENDPOINT_VOLUME),
            1,
            None,
            ctypes.byref(endpoint),
        )
        self._release([enumerator, device])
        if hr < 0 or not endpoint.value:
            return None
        return endpoint

    def _register_events(self, control: ctypes.c_void_p, key: str) -> None:
        if not key:
            return
        with self._registry_lock:
            if key in self._registered:
                return
        events = _SessionEvents()
        events.vtbl = _EVENT_VTBL_PTR
        events.slot = next(_EVENT_SLOT_IDS)
        events.refs = 1
        # The registration is tied to the lifetime of the session control
        # object, so take an extra reference that outlives the poll.
        _call(control, 1, restype=ctypes.c_ulong)
        with _EVENT_LOCK:
            _EVENT_SLOTS[int(events.slot)] = {
                "player": weakref.ref(self),
                "key": key,
                "alive": True,
                "control": ctypes.c_void_p(control.value),
                "slot": int(events.slot),
            }
        # COM may keep calling after a disconnect, so never free the struct.
        _EVENT_STRUCTS.append(events)
        hr = _call(
            control,
            _VT_REGISTER_SESSION_NOTIFICATION,
            [ctypes.c_void_p],
            ctypes.cast(ctypes.byref(events), ctypes.c_void_p),
        )
        if hr < 0:
            log.debug("RegisterAudioSessionNotification failed: %#x", hr & 0xFFFFFFFF)
            with _EVENT_LOCK:
                payload = _EVENT_SLOTS.get(int(events.slot))
                control_ptr = None
                if payload is not None:
                    payload["alive"] = False
                    control_ptr = payload.get("control")
                    payload["control"] = None
            if control_ptr is not None:
                self._release([control_ptr])
            return
        with self._registry_lock:
            self._registered[key] = int(events.slot)

    # ---- COM plumbing -----------------------------------------------------
    def _sessions(self) -> tuple[list[dict[str, Any]], list[ctypes.c_void_p]]:
        sessions: list[dict[str, Any]] = []
        pointers: list[ctypes.c_void_p] = []
        self._prune()
        ole = self._ole
        try:
            ole.CoCreateInstance.argtypes = [
                ctypes.POINTER(_Guid),
                ctypes.c_void_p,
                wintypes.DWORD,
                ctypes.POINTER(_Guid),
                ctypes.POINTER(ctypes.c_void_p),
            ]
            enumerator = ctypes.c_void_p()
            hr = ole.CoCreateInstance(
                ctypes.byref(_CLSID_ENUM),
                None,
                1,
                ctypes.byref(_IID_ENUM),
                ctypes.byref(enumerator),
            )
            if hr < 0 or not enumerator.value:
                return sessions, pointers
            pointers.append(enumerator)

            device = ctypes.c_void_p()
            hr = _call(
                enumerator,
                _VT_GET_DEFAULT_ENDPOINT,
                [wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)],
                0,  # eRender
                1,  # eMultimedia
                ctypes.byref(device),
            )
            if hr < 0 or not device.value:
                return sessions, pointers
            pointers.append(device)

            manager = ctypes.c_void_p()
            hr = _call(
                device,
                _VT_DEVICE_ACTIVATE,
                [
                    ctypes.POINTER(_Guid),
                    wintypes.DWORD,
                    ctypes.c_void_p,
                    ctypes.POINTER(ctypes.c_void_p),
                ],
                ctypes.byref(_IID_MANAGER),
                1,
                None,
                ctypes.byref(manager),
            )
            if hr < 0 or not manager.value:
                return sessions, pointers
            pointers.append(manager)

            session_enum = ctypes.c_void_p()
            hr = _call(
                manager,
                _VT_SESSION_ENUMERATOR,
                [ctypes.POINTER(ctypes.c_void_p)],
                ctypes.byref(session_enum),
            )
            if hr < 0 or not session_enum.value:
                return sessions, pointers
            pointers.append(session_enum)

            count = wintypes.DWORD()
            hr = _call(
                session_enum,
                _VT_GET_COUNT,
                [ctypes.POINTER(wintypes.DWORD)],
                ctypes.byref(count),
            )
            if hr < 0:
                return sessions, pointers
            for index in range(int(count.value)):
                control = ctypes.c_void_p()
                _call(
                    session_enum,
                    _VT_GET_SESSION,
                    [wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)],
                    index,
                    ctypes.byref(control),
                )
                if not control.value:
                    continue
                pointers.append(control)
                control2 = self._query(control, _IID_CONTROL2)
                speaker = self._query(control, _IID_VOLUME)
                if control2.value:
                    pointers.append(control2)
                if speaker.value:
                    pointers.append(speaker)

                aumid = ""
                if control2.value:
                    identifier = ctypes.c_wchar_p()
                    hr = _call(
                        control2,
                        _VT_GET_SESSION_IDENTIFIER,
                        [ctypes.POINTER(ctypes.c_wchar_p)],
                        ctypes.byref(identifier),
                    )
                    if hr >= 0 and identifier.value:
                        aumid = identifier.value
                        ole.CoTaskMemFree(ctypes.cast(identifier, ctypes.c_void_p))

                pid = 0
                if control2.value:
                    pid_value = wintypes.DWORD()
                    _call(
                        control2,
                        _VT_GET_PROCESS_ID,
                        [ctypes.POINTER(wintypes.DWORD)],
                        ctypes.byref(pid_value),
                    )
                    pid = int(pid_value.value)

                level = None
                if speaker.value:
                    value = ctypes.c_float()
                    hr = _call(
                        speaker,
                        _VT_GET_MASTER_VOLUME,
                        [ctypes.POINTER(ctypes.c_float)],
                        ctypes.byref(value),
                    )
                    if hr >= 0:
                        level = float(value.value)

                process, executable = self._process_info(pid)
                key = aumid or (f"pid:{pid}" if pid else "")
                if control.value and key:
                    try:
                        self._register_events(control, key)
                    except (OSError, ValueError):
                        pass
                sessions.append(
                    {
                        "aumid": aumid,
                        "pid": pid,
                        "process": process,
                        "executable": executable,
                        "volume": level,
                        "speaker": speaker,
                    }
                )
        except (OSError, ValueError):
            pass
        return sessions, pointers

    def _query(self, ptr: ctypes.c_void_p, iid: _Guid) -> ctypes.c_void_p:
        out = ctypes.c_void_p()
        try:
            _call(
                ptr,
                _VT_QUERY_INTERFACE,
                [ctypes.POINTER(_Guid), ctypes.POINTER(ctypes.c_void_p)],
                ctypes.byref(iid),
                ctypes.byref(out),
            )
        except (OSError, ValueError):
            pass
        return out

    @staticmethod
    def _release(pointers: list[ctypes.c_void_p]) -> None:
        for ptr in pointers:
            if ptr.value:
                try:
                    _call(ptr, _VT_RELEASE)
                except (OSError, ValueError):
                    pass

    @staticmethod
    def _process_info(pid: int) -> tuple[str, str]:
        if not pid:
            return "", ""
        try:
            process = psutil.Process(pid)
            name = process.name()
            try:
                executable = process.exe()
            except (psutil.AccessDenied, psutil.NoSuchProcess):
                executable = ""
            return name, executable
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            return "", ""
