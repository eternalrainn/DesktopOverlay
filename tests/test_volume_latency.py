"""Focused regression test: volume glyph must react immediately (v1.4.3)."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from pathlib import Path as _Path
ROOT = _Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest

app = QApplication([])

from overlay.theme import set_palette
from overlay.widgets import MediaWidget, VolumeGlyph

set_palette("dark", 0.5, "#8FE3C0")

# --- glyph state machine ---------------------------------------------------
glyph = VolumeGlyph()
assert glyph._level_key == "high"
for level, expected in (
    (0.0, "mute"),
    (0.01, "low"),
    (0.33, "low"),
    (0.34, "medium"),
    (0.66, "medium"),
    (0.67, "high"),
    (1.0, "high"),
):
    glyph.set_level(level)
    assert glyph._level_key == expected, (level, glyph._level_key)
glyph.set_level(None)
assert glyph._level_key == "high"
glyph.set_level("0.1")
assert glyph._level_key == "low", glyph._level_key
glyph.close()
print("glyph state machine ok")

# --- MediaWidget: local slider changes update the glyph instantly ----------
widget = MediaWidget(
    "media",
    {"x": 40, "y": 40, "w": 460, "h": 132},
    on_moved=lambda *args: None,
)
widget.show()
widget.set_track("Test Track", "Artist")
QTest.qWait(260)
assert widget._has_track

# Start from a known state and make sure the guard is not armed.
widget._volume_guard.invalidate()
widget.set_volume(0.9)
assert widget.volume_glyph._level_key == "high"

requests: list[tuple[str, int]] = []
widget.volumeRequested.connect(lambda source, value: requests.append((source, value)))

# Dragging: a press + value change applies the new level without waiting.
widget._volume_pressed()
assert widget._volume_dragging is True
widget.volume_slider.setValue(20)
assert widget.volume_glyph._level_key == "low", widget.volume_glyph._level_key
assert widget.volume_value.text() == "20%"
assert requests and requests[-1][1] == 20, requests
assert widget._volume_guard.isValid()

# Releasing keeps the glyph in sync with the slider and clears the flag.
widget.volume_slider.setValue(55)
widget._volume_released()
assert widget._volume_dragging is False
assert widget.volume_glyph._level_key == "medium", widget.volume_glyph._level_key
print("local slider updates glyph immediately")

# Keyboard / wheel / groove clicks never emit sliderPressed: the flag must
# stay clear so the poll keeps updating the icon afterwards.
widget.volume_slider.setValue(95)
assert widget._volume_dragging is False, "dragging flag stuck without a press"
assert widget.volume_glyph._level_key == "high"
print("no stuck dragging flag")

# --- guard: 180 ms settle window, not 700 ms -------------------------------
widget.volume_glyph.set_level(0.9)
widget._volume_guard.restart()
assert widget.volume_glyph._level_key == "high"
widget.set_volume(0.05)  # inside the guard: must be ignored
assert widget.volume_glyph._level_key == "high", "guard did not suppress poll"
QTest.qWait(230)
widget.set_volume(0.05)  # guard expired: must apply now
assert widget.volume_glyph._level_key == "low", "poll ignored after 180 ms"
assert widget.volume_value.text() == "5%"
print("180 ms guard ok")

# --- redundant updates keep the same text/level (no repaint churn) ---------
widget.set_volume(0.05)
assert widget.volume_value.text() == "5%"
assert widget.volume_glyph._level_key == "low"

# --- dead source hides the cluster ----------------------------------------
widget.set_volume(None)
assert widget.volume_value.text() == "\u2014"
assert not widget.volume_glyph.isVisible()
widget.set_source("")
assert widget.volume_value.text() == "\u2014"
print("unavailable state ok")

widget.close()
QTest.qWait(20)

# --- polling interval in main.py ------------------------------------------
source = (ROOT / "main.py").read_text(encoding="utf-8")
assert re.search(r"volume_timer\.start\(250\)", source), "poll interval is not 250 ms"
assert "volume_timer.start(700)" not in source
print("poll interval 250 ms ok")

print("ALL VOLUME LATENCY TESTS PASSED")
