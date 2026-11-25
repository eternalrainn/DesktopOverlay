"""Windows Media Session bridge for the media widget (SMTC / winsdk)."""

from __future__ import annotations

import asyncio
import logging
import threading

from PyQt6.QtCore import QObject, pyqtSignal
from winsdk.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionManager as SessionManager,
)
from winsdk.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionPlaybackStatus as PlaybackStatus,
)
from winsdk.windows.storage.streams import DataReader

_LOG = logging.getLogger(__name__)

# WinRT TimeSpan uses 100-nanosecond ticks.
TICKS_PER_MS = 10_000


def seek_ticks(position_ms: int) -> int:
    """Convert milliseconds to SMTC ticks, avoiding an exact zero seek.

    Some players acknowledge ``TryChangePlaybackPositionAsync(0)`` with True
    but keep playing from the old position.  One millisecond is perceived as
    the very beginning and is accepted normally.
    """

    return max(1, int(position_ms)) * TICKS_PER_MS


class MediaController(QObject):
    trackChanged = pyqtSignal(str, str)
    artChanged = pyqtSignal(bytes)
    timelineChanged = pyqtSignal(int, int)  # position_ms, duration_ms
    playbackChanged = pyqtSignal(bool)
    statusChanged = pyqtSignal(str)
    sourceChanged = pyqtSignal(str)  # source_app_user_model_id of current session

    def __init__(self, interval_ms: int = 500) -> None:
        super().__init__()
        self.interval_ms = max(200, int(interval_ms))
        self._stop = threading.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._manager = None
        self._last_status: str | None = None
        self._last_track_key: str | None = None
        self._last_position_ms = -1
        self._last_duration_ms = -1
        self._last_source = ""
        self._last_playing: bool | None = None
        self._no_session = False
        self._thread: threading.Thread | None = None

    # ---- lifecycle -------------------------------------------------------
    def start(self) -> None:
        """Start polling. Called after the UI has connected all signals so the
        first track (or the idle state) cannot be emitted into the void."""
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._thread_main, name="winsdk-media", daemon=True
        )
        self._thread.start()

    # ---- background loop -------------------------------------------------
    def _thread_main(self) -> None:
        # winsdk initialises COM for this thread itself; doing it manually with
        # COINIT_APARTMENTTHREADED makes thumbnail.open_read_async() hang.
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._poll())
        except Exception:
            _LOG.exception("Медиа-поток остановился")
        finally:
            self._loop.close()
            self._loop = None

    async def _poll(self) -> None:
        while not self._stop.is_set():
            try:
                await self._update_once()
            except Exception as exc:  # keep the overlay alive on API hiccups
                _LOG.debug("Ошибка опроса медиа: %s", exc, exc_info=True)
                self._emit_status(f"Медиа: {type(exc).__name__}")
            await asyncio.sleep(self.interval_ms / 1000.0)

    async def _get_manager(self):
        if self._manager is None:
            self._manager = await SessionManager.request_async()
        return self._manager

    async def _get_session(self):
        manager = await self._get_manager()
        return manager.get_current_session()

    def _emit_status(self, text: str) -> None:
        if text != self._last_status:
            self._last_status = text
            self.statusChanged.emit(text)

    def _emit_source(self, source: str) -> None:
        source = str(source or "")
        if source != self._last_source:
            self._last_source = source
            self.sourceChanged.emit(source)

    def _emit_timeline(self, position_ms: int, duration_ms: int) -> None:
        if position_ms != self._last_position_ms or duration_ms != self._last_duration_ms:
            self._last_position_ms = position_ms
            self._last_duration_ms = duration_ms
            self.timelineChanged.emit(position_ms, duration_ms)

    async def _load_art(self, props) -> None:
        stream = None
        try:
            thumbnail = props.thumbnail if props else None
            if not thumbnail:
                return
            stream = await thumbnail.open_read_async()
            size = int(stream.size)
            if size <= 0:
                return
            reader = DataReader(stream)
            await reader.load_async(size)
            buffer = bytearray(size)
            reader.read_bytes(buffer)
            self.artChanged.emit(bytes(buffer))
        except Exception:
            _LOG.debug("Не удалось загрузить обложку", exc_info=True)
            self.artChanged.emit(b"")
        finally:
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    _LOG.debug("Не удалось закрыть поток обложки", exc_info=True)

    async def _update_once(self) -> None:
        session = await self._get_session()
        if session is None:
            # Emit the idle state once. Repeating it every poll made the media
            # widget replay its fade animation twice a second (visible flicker).
            if not self._no_session:
                self._no_session = True
                self._last_track_key = None
                self._last_playing = None
                self.trackChanged.emit("", "")
                self.artChanged.emit(b"")
                self._emit_timeline(0, 0)
                self.playbackChanged.emit(False)
            self._emit_source("")
            self._emit_status("Нет активной медиасессии")
            return

        self._no_session = False
        self._emit_source(str(getattr(session, "source_app_user_model_id", "") or ""))
        props = await session.try_get_media_properties_async()
        title = (props.title if props else "") or ""
        artist = (props.artist if props else "") or ""
        album = (getattr(props, "album_title", "") if props else "") or ""
        track_key = f"{title}\x00{artist}\x00{album}"

        if track_key != self._last_track_key:
            self._last_track_key = track_key
            self.trackChanged.emit(title, artist)
            self.artChanged.emit(b"")
            await self._load_art(props)

        timeline = session.get_timeline_properties()
        position_ms = int(timeline.position.total_seconds() * 1000)
        duration_ms = int(timeline.end_time.total_seconds() * 1000)
        self._emit_timeline(position_ms, duration_ms)

        info = session.get_playback_info()
        playing = info.playback_status == PlaybackStatus.PLAYING
        if playing != self._last_playing:
            self._last_playing = playing
            self.playbackChanged.emit(playing)
        self._emit_status("Воспроизведение" if playing else "Пауза")

    # ---- commands --------------------------------------------------------
    def _schedule(self, coro) -> None:
        loop = self._loop
        if loop and loop.is_running():
            asyncio.run_coroutine_threadsafe(coro, loop)

    async def _command(self, action: str, argument: int = 0) -> None:
        session = await self._get_session()
        if session is None:
            return
        if action == "seek":
            await session.try_change_playback_position_async(
                seek_ticks(argument)
            )
            return
        commands = {
            "previous": session.try_skip_previous_async,
            "next": session.try_skip_next_async,
            "toggle": session.try_toggle_play_pause_async,
        }
        method = commands.get(action)
        if method:
            await method()

    def previous(self) -> None:
        self._schedule(self._command("previous"))

    def next(self) -> None:
        self._schedule(self._command("next"))

    def toggle(self) -> None:
        self._schedule(self._command("toggle"))

    def seek(self, position_ms: int) -> None:
        self._schedule(self._command("seek", int(position_ms)))

    # ---- lifecycle -------------------------------------------------------
    def set_interval(self, interval_ms: int) -> None:
        self.interval_ms = max(200, int(interval_ms))

    def stop(self) -> None:
        thread = self._thread
        if thread is None:
            return
        self._stop.set()
        loop = self._loop
        if loop and loop.is_running():
            loop.call_soon_threadsafe(loop.stop)
        thread.join(timeout=2.0)
        self._thread = None
