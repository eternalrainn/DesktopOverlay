"""Event-driven volume updates and master-volume fallback (v1.5.0)."""

from __future__ import annotations

import os
import sys
import time
import wave

from pathlib import Path as _Path
ROOT = _Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest

app = QApplication([])

from overlay.volume import PlayerVolume

# A silent looping WAV guarantees an active session without making noise.
silence = os.path.join(os.environ["TEMP"], "opencode_volume_test.wav")
if not os.path.exists(silence):
    with wave.open(silence, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(22050)
        handle.writeframes(b"\x00\x00" * 22050)

import winsound

winsound.PlaySound(
    silence,
    winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_LOOP,
)
QTest.qWait(300)

volume = PlayerVolume()
try:
    # --- device master volume and fallback --------------------------------
    master = volume.master_volume()
    assert master is not None and 0.0 <= master <= 1.0, master
    fallback = volume.current("__opencode_missing_app__.exe")
    assert fallback is not None, "no fallback level"
    assert abs(fallback - master) < 1e-5, (fallback, master)
    print("master fallback ok:", round(master, 3))

    sessions, pointers = volume._sessions()
    volume._release(pointers)
    assert sessions, "no audio sessions"
    target = next(
        (s for s in sessions if s["pid"] == 0 and s["volume"] is not None),
        None,
    ) or next((s for s in sessions if s["volume"] is not None), None)
    assert target is not None, sessions
    source = target["aumid"] or target["process"]
    original = float(target["volume"])
    print("event target:", target["pid"], target["process"] or "system sounds")

    # --- WASAPI pushes volume changes -------------------------------------
    refreshed: list[float] = []
    volume.refresh.connect(lambda: refreshed.append(time.perf_counter()))
    registered = len(volume._registered)
    assert registered > 0, "no session registered for events"

    # Polling must not duplicate registrations.
    for _ in range(4):
        volume.current(source)
        QTest.qWait(40)
    assert len(volume._registered) == registered, volume._registered

    new_level = 0.37 if abs(original - 0.37) > 0.03 else 0.63
    started = time.perf_counter()
    assert volume.set_volume(source, int(round(new_level * 100))) is True
    for _ in range(150):
        QTest.qWait(10)
        if refreshed:
            break
    latency = (refreshed[0] - started) * 1000 if refreshed else None
    assert refreshed, "no push notification from WASAPI"
    assert latency is not None and latency < 700, latency
    level = volume.current(source)
    assert level is not None and abs(level - new_level) < 0.02, level
    print("push notification ok:", round(latency, 1), "ms")

    # --- restore ----------------------------------------------------------
    volume.set_volume(source, int(round(original * 100)))
    QTest.qWait(200)
    restored = volume.current(source)
    assert restored is not None and abs(restored - original) < 0.02, restored
    print("restored to", round(original, 3))

    # --- missing session routes to the device master volume ---------------
    calls: list[float] = []
    volume.set_system_volume = lambda level: calls.append(level) or True  # type: ignore[method-assign]
    assert volume.set_volume("__opencode_missing_app__.exe", 55) is True
    assert calls == [55], calls
    print("fallback routing ok")

    # --- end-to-end: event -> poll -> media card glyph --------------------
    from overlay.theme import set_palette
    from overlay.widgets import MediaWidget

    set_palette("dark", 0.5, "#8FE3C0")
    widget = MediaWidget(
        "media",
        {"x": 40, "y": 40, "w": 460, "h": 132},
        on_moved=lambda *args: None,
    )
    widget.show()
    widget.set_track("Test Track", "Artist")
    widget.set_source(source)
    QTest.qWait(260)
    assert widget._has_track
    widget.set_volume(volume.current(widget.current_source))
    volume.refresh.connect(
        lambda: widget.set_volume(volume.current(widget.current_source))
    )
    assert widget.volume_glyph._level_key == "high"
    assert volume.set_volume(source, 25) is True
    for _ in range(120):
        QTest.qWait(10)
        if widget.volume_glyph._level_key == "low":
            break
    assert widget.volume_glyph._level_key == "low", widget.volume_glyph._level_key
    assert widget.volume_value.text() == "25%", widget.volume_value.text()
    widget.close()
    QTest.qWait(50)
    print("media card follows push events ok")
    volume.set_volume(source, int(round(original * 100)))
finally:
    winsound.PlaySound(None, winsound.SND_PURGE)
    volume.close()
    QTest.qWait(100)

print("ALL VOLUME EVENT TESTS PASSED")
