"""Seek-to-start fix, grab feedback animation and the black accent."""

import sys

from pathlib import Path as _Path
ROOT = _Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from overlay.media import seek_ticks
from overlay.theme import ACCENT_PRESETS, set_palette
from overlay.widgets import MediaWidget

app = QApplication(sys.argv)

# --- SMTC must never receive an exact zero seek ---------------------------
assert seek_ticks(0) == 10_000, seek_ticks(0)
assert seek_ticks(1) == 10_000, seek_ticks(1)
assert seek_ticks(1234) == 12_340_000, seek_ticks(1234)
assert seek_ticks(-50) == 10_000, seek_ticks(-50)
print("seek ticks ok")

# --- black accent preset --------------------------------------------------
assert ("Чёрный", "#000000") in ACCENT_PRESETS, ACCENT_PRESETS
set_palette("light", 0.8, "#000000")
from overlay.theme import accent_color
assert accent_color().name() == "#000000", accent_color().name()
print("black accent ok")

# --- grab animation and seek-to-zero guard -------------------------------
set_palette("dark", 0.5, "#8FE3C0")
media = MediaWidget(
    "media",
    {"x": 100, "y": 100, "w": 460, "h": 132},
    on_moved=lambda *values: None,
)
media.show()
media.set_timeline(60_000, 180_000)
QTest.qWait(30)

seeked: list[int] = []
media.seekRequested.connect(seeked.append)

# Stand-in for a player that ignored the old position: a stale poll comes in
# after the user drags the handle to the very beginning.
media._begin_seek()
media._seek_from_x(0.0)
assert media.slider.value() == 0, media.slider.value()
media._finish_seek()
assert seeked and seeked[-1] == 0, seeked
assert media.slider._active is False
QTest.qWait(180)
assert media.slider.glow_progress < 0.15, media.slider.glow_progress

media.set_timeline(60_000, 180_000)  # stale pre-seek poll
assert media.slider.value() < 1_500, media.slider.value()
assert media._seek_target_ms == 0, media._seek_target_ms
print("stale poll after seek-to-zero ignored", media.slider.value())

media.set_timeline(250, 180_000)  # seek really landed
assert abs(media.slider.value() - 250) < 1_500, media.slider.value()
assert media._seek_target_ms is None
print("fresh poll accepted", media.slider.value())

# Handle visibly reacts while grabbed: bigger/accented pixels than at rest.
idle = media.slider.grab().toImage()
media._begin_seek()
QTest.qWait(220)
assert media.slider.glow_progress > 0.9, media.slider.glow_progress
active = media.slider.grab().toImage()
changed = 0
for y in range(min(idle.height(), active.height())):
    for x in range(min(idle.width(), active.width())):
        if idle.pixelColor(x, y) != active.pixelColor(x, y):
            changed += 1
assert changed > 40, changed
print("grab animation visible, changed pixels:", changed)
media._finish_seek()
QTest.qWait(220)
assert media.slider.glow_progress < 0.15, media.slider.glow_progress
media.close()

print("SEEK START / SLIDER GLOW TESTS PASSED")
