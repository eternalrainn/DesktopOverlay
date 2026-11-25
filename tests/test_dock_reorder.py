"""Dock icon drag-reorder persistence (v1.6.0)."""

from __future__ import annotations

import os
import sys

from pathlib import Path as _Path
ROOT = _Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

app = QApplication(sys.argv)

from overlay.theme import DEFAULT_ACCENT, set_palette
from overlay.widgets import DockWidget

set_palette("dark", 0.5, DEFAULT_ACCENT)


class FakeConfig:
    system_interval_ms = 1500

    def __init__(self, items):
        self._items = [dict(item) for item in items]

    @property
    def dock_items(self):
        return [dict(item) for item in self._items]

    def save_dock_items(self, items):
        self._items = [dict(item) for item in items]


def send_mouse(widget, kind, global_pos, button, buttons):
    local = QPointF(widget.mapFromGlobal(global_pos))
    event = QMouseEvent(
        kind,
        local,
        QPointF(global_pos),
        button,
        buttons,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(widget, event)


items = [
    {"id": "a", "name": "A", "path": "", "args": []},
    {"id": "b", "name": "B", "path": "", "args": []},
    {"id": "c", "name": "C", "path": "", "args": []},
]
config = FakeConfig(items)
dock = DockWidget(
    "dock",
    {"x": 100, "y": 100, "w": 372, "h": 92},
    config=config,
    notify=lambda *values: None,
    on_resized=lambda *values: None,
    on_moved=lambda *values: None,
)
dock.show()
QTest.qWait(160)
dock._running_timer.stop()

buttons = dock._app_buttons
assert [button.item_id for button in buttons] == ["a", "b", "c"]
first, last = buttons[0], buttons[2]

clicked = []
first.clicked.connect(lambda: clicked.append("first"))

start = first.mapToGlobal(QPoint(first.width() // 2, first.height() // 2))
end = last.mapToGlobal(QPoint(last.width() - 2, last.height() // 2))
send_mouse(first, QEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
send_mouse(first, QEvent.Type.MouseMove, end, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
send_mouse(first, QEvent.Type.MouseButtonRelease, end, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
QTest.qWait(80)

assert [item["id"] for item in config.dock_items] == ["b", "c", "a"], config.dock_items
assert [button.item_id for button in dock._app_buttons] == ["b", "c", "a"]
assert clicked == [], clicked
print("drag reorder ok")

# A rebuild must keep the saved order.
dock.rebuild(config)
QTest.qWait(80)
dock._running_timer.stop()
assert [button.item_id for button in dock._app_buttons] == ["b", "c", "a"]
print("order persisted across rebuild ok")

# A plain click still launches the app; the drag must not swallow it.
launched = []
dock._activate = lambda item: launched.append(item["id"])  # type: ignore[method-assign]
target = dock._app_buttons[1]
point = target.mapToGlobal(QPoint(target.width() // 2, target.height() // 2))
send_mouse(target, QEvent.Type.MouseButtonPress, point, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
send_mouse(target, QEvent.Type.MouseButtonRelease, point, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
QTest.qWait(50)
assert launched == ["c"], launched
print("plain click preserved ok")

dock.close()
QTest.qWait(30)
print("ALL DOCK REORDER TESTS PASSED")
