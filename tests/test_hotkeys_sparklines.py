import os
import sys
import tempfile

from pathlib import Path as _Path
ROOT = _Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from PyQt6.QtCore import QPoint, QRectF
from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest

app = QApplication(sys.argv)

from overlay.hotkeys import (
    MOD_ALT,
    MOD_CONTROL,
    MOD_SHIFT,
    MOD_WIN,
    HotkeyManager,
    parse_sequence,
)
from overlay.config import DEFAULT_CONFIG, Config
from overlay.widgets import Sparkline, SystemWidget

# --- sequence parsing ------------------------------------------------------
assert parse_sequence("Ctrl+Alt+O") == (MOD_CONTROL | MOD_ALT, ord("O"))
assert parse_sequence("ctrl + shift + f5") == (MOD_CONTROL | MOD_SHIFT, 0x74)
assert parse_sequence("Win+Space") == (MOD_WIN, 0x20)
assert parse_sequence("Alt+PageDown") == (MOD_ALT, 0x22)
assert parse_sequence("Alt+`") == (MOD_ALT, 0xC0)
assert parse_sequence("Ctrl+Alt+Space") == (MOD_CONTROL | MOD_ALT, 0x20)
assert parse_sequence("Ctrl+Alt+Right") == (MOD_CONTROL | MOD_ALT, 0x27)
assert parse_sequence("Ctrl+Alt+Left") == (MOD_CONTROL | MOD_ALT, 0x25)
assert parse_sequence("O") is None, "plain keys must be rejected"
assert parse_sequence("Ctrl+Alt") is None
assert parse_sequence("Ctrl+O+P") is None
assert parse_sequence("") is None
print("sequence parsing ok")

# --- real registration and conflict detection -----------------------------
events: list[str] = []
manager = HotkeyManager(events.append)
ok, error = manager.register("probe", "Ctrl+Alt+Shift+F12")
assert ok, error
second = HotkeyManager(events.append)
ok2, error2 = second.register("probe", "Ctrl+Alt+Shift+F12")
assert not ok2 and "занято" in error2, (ok2, error2)
print("registration ok, conflict reported:", error2)
second.close()
manager.unregister_all()

# --- sparkline capacity and paint -----------------------------------------
spark = Sparkline(capacity=5, fixed_max=100)
for value in (10, 20, 30, 40, 50, 60, 70):
    spark.add(value)
assert spark.values() == [30.0, 40.0, 50.0, 60.0, 70.0], spark.values()
spark.resize(120, 14)
image = QImage(120, 14, QImage.Format.Format_ARGB32)
image.fill(0)
painter = QPainter(image)
spark.render(painter, QPoint(0, 0))
painter.end()
print("sparkline ok", spark.values())

# --- system widget fits the saved 340x124 card ----------------------------
widget = SystemWidget(
    "system",
    {"x": 40, "y": 40, "w": 340, "h": 124},
    on_moved=lambda *args: None,
    warning_gb=10,
    interval_ms=60000,
)
widget.show()
QTest.qWait(100)
for _ in range(5):
    widget.update_stats()
    QTest.qWait(20)

print(
    "system size:",
    widget.width(),
    widget.height(),
    "minHint:",
    widget.minimumSizeHint().width(),
    widget.minimumSizeHint().height(),
)
assert widget.minimumSizeHint().height() <= 124, widget.minimumSizeHint()
assert widget._rows["cpu"]["spark"].values(), "cpu sparkline empty"
assert widget._rows["ram"]["spark"].values(), "ram sparkline empty"
assert widget._rows["net"]["spark"].values(), "net sparkline empty"
assert "%" in widget._rows["cpu"]["value"].text()
assert "↓" in widget._rows["net"]["value"].text()
assert widget._rows["disk"]["value"].text().endswith("ГБ")
print("labels:", widget._rows["cpu"]["value"].text(), widget._rows["ram"]["value"].text(),
      widget._rows["net"]["value"].text(), widget._rows["disk"]["value"].text())

shot = widget.grab()
shot.save(str(_Path(tempfile.gettempdir()) / "desktop_overlay_system_widget.png"))
print("screenshot saved", shot.size())

# --- config defaults ------------------------------------------------------
assert DEFAULT_CONFIG["hotkeys"]["toggle_overlay"] == "Ctrl+Alt+O"
assert DEFAULT_CONFIG["hotkeys"]["media_toggle"] == "Ctrl+Alt+Space"
assert DEFAULT_CONFIG["hotkeys"]["media_next"] == "Ctrl+Alt+Right"
assert DEFAULT_CONFIG["hotkeys"]["media_previous"] == "Ctrl+Alt+Left"
from pathlib import Path

paths = Config(
    Path(
        tempfile.mkdtemp(prefix="hotkey_cfg_")
    ) / "config.json"
)
assert paths.hotkeys["reset_layout"] == "Ctrl+Alt+Shift+R"
assert paths.hotkeys["toggle_lock"] == "Ctrl+Alt+L"
assert paths.hotkeys["media_toggle"] == "Ctrl+Alt+Space"
assert paths.hotkeys["media_next"] == "Ctrl+Alt+Right"
assert paths.hotkeys["media_previous"] == "Ctrl+Alt+Left"
print("config hotkeys ok:", paths.hotkeys)

widget.close()
print("ALL TESTS PASSED")
