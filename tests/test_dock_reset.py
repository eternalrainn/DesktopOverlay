"""Regression: restoring/resetting the dock must keep it centred.

A saved layout can hold an older dock width (the dock is not user-resizable,
its width follows the icon count).  Reusing the old left edge shifted the whole
panel sideways after reset/reload.  Stored geometry is now treated as a centre
and the dock refits to its current buttons.
"""

import json
import sys
import tempfile
from pathlib import Path

from pathlib import Path as _Path
ROOT = _Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest

from overlay.config import Config
from overlay.layout import Layout
from overlay.theme import set_palette
from overlay.widgets import DockWidget

app = QApplication(sys.argv)
set_palette("dark", 0.5, "#8FE3C0")
screen = app.primaryScreen()
geo = screen.availableGeometry()
screen_center = geo.x() + geo.width() / 2.0

tmp = Path(tempfile.mkdtemp(prefix="dock_reset_"))
cfg = Config(tmp / "config.json")
# Five apps + add button was the state the 372x90 default came from.
cfg.save_dock_items([
    {"id": f"app{i}", "name": f"App {i}", "path": "", "args": []}
    for i in range(6)
])

layout_path = tmp / "layout.json"
layout_path.write_text(json.dumps({
    "locked": True,
    "dock": {"x": 774, "y": 948, "w": 372, "h": 90},
    "screen": {"x": 0, "y": 0, "w": geo.width(), "h": geo.height()},
}), encoding="utf-8")
layout = Layout(layout_path, screen)

saved = []

def save_geo(key, x, y, w, h):
    saved.append((key, x, y, w, h))
    layout.set_geometry(key, x, y, w, h)

dock = DockWidget(
    "dock", layout.get("dock"), config=cfg,
    on_moved=lambda *a: None, on_resized=save_geo,
)
dock.show()
QTest.qWait(60)

# --- startup with a stale width ------------------------------------------
assert dock.width() == 428, dock.geometry()
assert abs(dock.x() + dock.width() / 2 - screen_center) < 2, dock.geometry()
assert layout.get("dock")["w"] == 428, layout.get("dock")
print("startup refit ok", dock.geometry())

# --- reset layout (defaults hold the old 372 width) ----------------------
layout.reset(screen)
item = layout.get("dock")
assert item["w"] == 372, item
dock.restore_layout(item)
QTest.qWait(20)
assert dock.width() == 428, dock.geometry()
assert abs(dock.x() + dock.width() / 2 - screen_center) < 2, dock.geometry()
assert layout.get("dock")["w"] == 428, layout.get("dock")
print("reset keeps centre ok", dock.geometry())

# --- config reload: rebuild schedules a fit, then the restored layout ----
stale = {"x": 774, "y": 948, "w": 372, "h": 90}
dock.rebuild(cfg)
dock.restore_layout(stale)          # must override the pending rebuild fit
QTest.qWait(60)
assert dock.width() == 428, dock.geometry()
assert abs(dock.x() + dock.width() / 2 - screen_center) < 2, dock.geometry()
print("reload overrides pending fit ok", dock.geometry())

# --- user-moved dock: centre survives reload and icon add/remove ---------
target_center = 620.0
dock.setGeometry(int(round(target_center - 214)), 300, 428, 92)
layout.set_position("dock", dock.x(), dock.y())
dock.restore_layout(layout.get("dock"))
QTest.qWait(20)
assert abs(dock.x() + dock.width() / 2 - target_center) < 2, dock.geometry()

cfg.save_dock_items(cfg.dock_items + [
    {"id": "extra", "name": "Extra", "path": "", "args": []}
])
dock.rebuild(cfg)
QTest.qWait(60)
assert dock.width() == 484, dock.geometry()
assert abs(dock.x() + dock.width() / 2 - target_center) < 2, dock.geometry()
print("grow keeps centre ok", dock.geometry())

cfg.save_dock_items(cfg.dock_items[:-1])
dock.rebuild(cfg)
QTest.qWait(60)
assert dock.width() == 428, dock.geometry()
assert abs(dock.x() + dock.width() / 2 - target_center) < 2, dock.geometry()
print("shrink keeps centre ok", dock.geometry())

assert dock._on_resized is not None and saved, saved
dock.close()
print("DOCK RESET/CENTRE TESTS PASSED")
