"""Smoke checks for the media flicker fix and widget visibility config."""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path

from pathlib import Path as _Path
ROOT = _Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PyQt6.QtWidgets import QApplication

from overlay.config import Config
from overlay.media import MediaController
from overlay.widgets import MediaWidget

app = QApplication(sys.argv)

# --- MediaController: idle state must be emitted once ----------------------
controller = MediaController(interval_ms=500)


async def no_session():
    return None


controller._get_session = no_session  # type: ignore[method-assign]
counts = {"track": 0, "art": 0, "timeline": 0, "playing": 0}
controller.trackChanged.connect(lambda *_: counts.__setitem__("track", counts["track"] + 1))
controller.artChanged.connect(lambda *_: counts.__setitem__("art", counts["art"] + 1))
controller.timelineChanged.connect(lambda *_: counts.__setitem__("timeline", counts["timeline"] + 1))
controller.playbackChanged.connect(lambda *_: counts.__setitem__("playing", counts["playing"] + 1))

for _ in range(5):
    asyncio.run(controller._update_once())
controller.stop()

assert counts == {"track": 1, "art": 1, "timeline": 1, "playing": 1}, counts
print("idle media emits once:", counts)

# --- MediaWidget: identical track/art must not restart the fade ------------
widget = MediaWidget("media", {"w": 460, "h": 132}, on_moved=lambda *_: None)
widget.set_track("", "")
first = widget._fade_groups.get("text")
widget.set_track("", "")
assert widget._fade_groups.get("text") is first, "empty track re-triggered the fade"

widget.set_art(b"")
first_art = widget._fade_groups.get("art")
widget.set_art(b"")
assert widget._fade_groups.get("art") is first_art, "empty art re-triggered the fade"
print("repeated empty values are ignored")

# --- Config: visibility round-trip ----------------------------------------
with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / "config.json"
    path.write_text(json.dumps({"visible_widgets": {"clock": False}}), encoding="utf-8")
    config = Config(path)
    state = config.visible_widgets
    assert state["clock"] is False and state["notes"] is True, state
    config.set_widget_visible("notes", False)
    again = Config(path)
    assert again.visible_widgets["notes"] is False, again.visible_widgets
    print("visibility persisted:", again.visible_widgets)

print("OK")
