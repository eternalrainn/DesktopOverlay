"""Render ``docs/preview.png`` from the real widgets.

The composite uses the actual card renderers over a neutral gradient, so it
contains no personal desktop, window titles or user data, and it can be
regenerated after a visual change:

    python docs/make_preview.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_SCALE_FACTOR", "1")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRect
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QLinearGradient,
    QPainter,
    QRadialGradient,
)
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from overlay.theme import set_palette
from overlay.widgets import (
    ClockWidget,
    DockWidget,
    MediaWidget,
    NotesWidget,
    SystemWidget,
)

WIDTH, HEIGHT = 1600, 900
OUT = ROOT / "docs" / "preview.png"


class PreviewConfig:
    """Minimal config surface used by ``DockWidget``."""

    system_interval_ms = 1500

    def __init__(self, items: list[dict]) -> None:
        self._items = [dict(item) for item in items]

    @property
    def dock_items(self) -> list[dict]:
        return [dict(item) for item in self._items]

    def save_dock_items(self, items: list[dict]) -> None:
        self._items = [dict(item) for item in items]


def gradient_art() -> bytes:
    """Abstract 512 px album cover, saved as PNG bytes."""

    image = QImage(512, 512, QImage.Format.Format_ARGB32)
    gradient = QLinearGradient(0, 0, 512, 512)
    gradient.setColorAt(0.0, QColor("#8FE3C0"))
    gradient.setColorAt(0.5, QColor("#4E8FD6"))
    gradient.setColorAt(1.0, QColor("#1B2A44"))
    painter = QPainter(image)
    painter.fillRect(image.rect(), QBrush(gradient))
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(QColor(255, 255, 255, 70))
    painter.setBrush(QColor(255, 255, 255, 26))
    painter.drawEllipse(QPointF(330, 190), 120, 120)
    painter.setBrush(QColor(12, 18, 26, 90))
    painter.drawEllipse(QPointF(150, 360), 170, 170)
    painter.end()

    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    buffer.close()
    return bytes(data)


def wallpaper() -> QImage:
    image = QImage(WIDTH, HEIGHT, QImage.Format.Format_ARGB32)
    base = QLinearGradient(0, 0, WIDTH, HEIGHT)
    base.setColorAt(0.0, QColor("#0B0F14"))
    base.setColorAt(0.5, QColor("#121A22"))
    base.setColorAt(1.0, QColor("#1A2830"))
    painter = QPainter(image)
    painter.fillRect(image.rect(), QBrush(base))

    glow = QRadialGradient(QPointF(1120, 300), 760)
    glow.setColorAt(0.0, QColor(143, 227, 192, 34))
    glow.setColorAt(1.0, QColor(143, 227, 192, 0))
    painter.fillRect(image.rect(), QBrush(glow))

    glow = QRadialGradient(QPointF(280, 760), 620)
    glow.setColorAt(0.0, QColor(78, 143, 214, 26))
    glow.setColorAt(1.0, QColor(78, 143, 214, 0))
    painter.fillRect(image.rect(), QBrush(glow))
    painter.end()
    return image


def main() -> int:
    app = QApplication(sys.argv)
    set_palette("dark", 0.5, "#8FE3C0")

    tmp = Path(tempfile.mkdtemp(prefix="overlay_preview_"))
    notes_path = tmp / "notes.txt"
    notes_path.write_text(
        "Release checklist\n"
        "\u2022 crop the preview\n"
        "\u2022 update the README\n"
        "\u2022 tag v1.7.2\n"
        "\n"
        "Ctrl+Alt+O  show / hide\n"
        "Ctrl+Alt+L  lock layout\n",
        encoding="utf-8",
    )

    common = {"on_moved": lambda *values: None, "font_family": "Segoe UI"}
    clock = ClockWidget("clock", {"x": 56, "y": 56, "w": 320, "h": 132}, **common)
    system = SystemWidget(
        "system",
        {"x": WIDTH - 56 - 340, "y": 56, "w": 340, "h": 124},
        warning_gb=5,
        interval_ms=60000,
        **common,
    )
    media = MediaWidget("media", {"x": 570, "y": 330, "w": 460, "h": 132}, **common)
    media.set_track("Midnight Drive", "Neon Coast")
    media.set_art(gradient_art())
    media.set_timeline(74_000, 215_000)
    media.set_playing(True)
    media.set_volume(0.68)
    notes = NotesWidget(
        "notes",
        {"x": WIDTH - 56 - 340, "y": 236, "w": 340, "h": 240},
        notes_path=notes_path,
        **common,
    )

    dock_items = [
        {
            "id": "browser",
            "name": "Браузер",
            "path": r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            "args": [],
        },
        {"id": "explorer", "name": "Проводник", "path": "explorer.exe", "args": []},
        {"id": "terminal", "name": "Терминал", "path": "powershell.exe", "args": []},
        {"id": "notepad", "name": "Блокнот", "path": "notepad.exe", "args": []},
    ]
    config = PreviewConfig(dock_items)
    dock = DockWidget(
        "dock",
        {"x": 0, "y": 0, "w": 372, "h": 92},
        config=config,
        notify=lambda *values: None,
        on_resized=lambda *values: None,
        **common,
    )

    widgets = [clock, system, media, notes, dock]
    for widget in widgets:
        widget.show()
    QTest.qWait(220)
    system.update_stats()
    QTest.qWait(120)
    clock.time_label.setText("09:41:07")
    clock.date_label.setText("понедельник, 25 ноября 2026")
    dock._running_timer.stop()
    dock_x = (WIDTH - dock.width()) // 2
    dock.setGeometry(dock_x, HEIGHT - 56 - dock.height(), dock.width(), dock.height())
    QTest.qWait(60)

    canvas = wallpaper()
    painter = QPainter(canvas)
    for widget in widgets:
        pixmap = widget.grab()
        target = QRect(widget.x(), widget.y(), widget.width(), widget.height())
        painter.drawPixmap(target, pixmap)
    painter.end()

    canvas.save(str(OUT), "PNG")

    for widget in widgets:
        widget.close()
    QTest.qWait(60)
    print(f"wrote {OUT} ({OUT.stat().st_size / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
