import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path as _Path
ROOT = _Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QImage, QPainter, QPixmap
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from overlay.config import Config
from overlay.widgets import DockWidget, MediaWidget
from overlay.win_desktop import visible_windows, window_title, window_process_id

print("imports ok", flush=True)
app = QApplication([])
print("app ok", flush=True)

media = MediaWidget(
    "media",
    {"x": 0, "y": 0, "w": 460, "h": 132},
    lambda *_: None,
)

image = QImage(QSize(64, 64), QImage.Format.Format_ARGB32)
image.fill(Qt.GlobalColor.transparent)
painter = QPainter(image)
painter.fillRect(0, 0, 64, 64, Qt.GlobalColor.red)
painter.end()
from PyQt6.QtCore import QBuffer, QByteArray, QIODevice
byte_array = QByteArray()
buffer = QBuffer(byte_array)
buffer.open(QIODevice.OpenModeFlag.WriteOnly)
ok = image.save(buffer, "PNG")
buffer.close()
print("png saved", ok, len(byte_array), flush=True)
art = bytes(byte_array)

media.set_track("Тестовый трек", "Исполнитель")
media.set_art(art)
media.set_timeline(1000, 60000)
assert media.slider.value() == 1000, media.slider.value()

seeked = []
media.seekRequested.connect(seeked.append)
media.set_playing(True)
QTest.qWait(450)
value_after = media.slider.value()
print("interpolated", value_after)
assert value_after > 1200, value_after

media._begin_seek()
media._seek_from_x(media.slider.width() * 0.5)
media._finish_seek()
print("seeked", seeked)
assert seeked and abs(seeked[-1] - 30000) < 1000, seeked
assert abs(media.slider.value() - seeked[-1]) < 1000

# Stale SMTC poll right after seek must not roll the slider back.
media.set_timeline(1000, 60000)
assert media.slider.value() > 29000, media.slider.value()

paused_value = media.slider.value()
media.set_playing(False)
QTest.qWait(250)
assert media.slider.value() == paused_value, (paused_value, media.slider.value())

config = Config(_Path(tempfile.mkdtemp(prefix="todo_ui_")) / "config.json")
dock = DockWidget(
    "dock",
    {"x": 0, "y": 0, "w": 500, "h": 64},
    lambda *_: None,
    config=config,
)
buttons = [w for w in dock.card.findChildren(type(dock.buttons_layout.itemAt(1).widget()))]
print("dock buttons", len(buttons))
non_null = sum(1 for b in buttons if not b.app_icon.isNull())
print("non-null icons", non_null)

windows = visible_windows()
print("visible windows", len(windows))
for hwnd in windows[:3]:
    print("window", hwnd, window_process_id(hwnd), window_title(hwnd)[:60])

print("OK")
