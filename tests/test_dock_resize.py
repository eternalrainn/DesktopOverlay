import json, sys, tempfile
from pathlib import Path

from pathlib import Path as _Path
ROOT = _Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest

app = QApplication(sys.argv)
from overlay.config import Config
from overlay.layout import Layout
from overlay.widgets import DockWidget

tmp = Path(tempfile.mkdtemp(prefix="dock_fit_"))
layout_path = tmp / "layout.json"
geo = app.primaryScreen().availableGeometry()
layout_path.write_text(json.dumps({
    "dock": {"x": (geo.width() - 372) // 2, "y": geo.height() - 132, "w": 372, "h": 90},
    "locked": False,
    "screen": {"x": geo.x(), "y": geo.y(), "w": geo.width(), "h": geo.height()},
}), encoding="utf-8")
layout = Layout(layout_path, app.primaryScreen())

cfg = Config(tmp / "config.json")
base = [dict(i) for i in cfg.dock_items]

def on_resized(key, x, y, w, h):
    layout.set_geometry(key, x, y, w, h)

dock = DockWidget("dock", layout.get("dock"), config=cfg, notify=lambda *a: None,
                  on_moved=lambda *a: None, on_resized=on_resized, font_family="Segoe UI")
dock._update_running_indicators = lambda: None
dock.show()
QTest.qWait(200)

start = (dock.x(), dock.width())
print("start", start, "h", dock.height())

cfg.data["dock_items"] = [dict(i) for i in base] + [{**base[0], "id": "extra"}]
dock.rebuild(cfg)
QTest.qWait(200)
added = (dock.x(), dock.width())
print("added", added, "saved", layout.get("dock"))
assert added[1] == start[1] + 56, (start, added)
assert dock.x() + dock.width() // 2 == start[0] + start[1] // 2, (start, added)
assert layout.get("dock")["w"] == added[1]

cfg.data["dock_items"] = [dict(i) for i in base]
dock.rebuild(cfg)
QTest.qWait(200)
removed = (dock.x(), dock.width())
print("removed", removed, "saved", layout.get("dock"))
assert removed == start, (start, removed)
assert layout.get("dock")["w"] == start[1] and layout.get("dock")["x"] == start[0]

dock.close()
print("DOCK RESIZE TESTS PASSED")
