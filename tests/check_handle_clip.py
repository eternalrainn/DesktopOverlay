"""Verify the slider handle stays fully inside the widget at 0 / 50 / 100%.

The crop is taken from the whole card so the composite background matches
what the user actually sees.  A bright handle on the dark theme makes the
handle pixels easy to isolate in idle, hover and grabbed states.
"""

import sys
import tempfile

from pathlib import Path as _Path
ROOT = _Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from overlay.theme import set_palette
from overlay.widgets import MediaWidget

app = QApplication(sys.argv)
OUT = str(_Path(tempfile.gettempdir()))


def handle_pixels(image):
    """Bright pixels: the handle body, not the groove or the accent fill."""

    points = []
    for y in range(image.height()):
        for x in range(image.width()):
            color = image.pixelColor(x, y)
            if min(color.red(), color.green(), color.blue()) > 170:
                points.append((x, y))
    return points


def column_span(points, x):
    return sum(1 for point in points if point[0] == x)


def row_span(points, y):
    return sum(1 for point in points if point[1] == y)


def slider_crop(media):
    origin = media.slider.mapTo(media, QPoint(0, 0))
    return media.grab().toImage().copy(
        origin.x(), origin.y(), media.slider.width(), media.slider.height()
    )


set_palette("dark", 1.0, "#8FE3C0")
media = MediaWidget(
    "media", {"x": 0, "y": 0, "w": 460, "h": 132},
    on_moved=lambda *values: None,
)
media.set_track("pop quiz", "heroinsick")
media.set_timeline(66_000, 105_000)
media.show()
QTest.qWait(120)

slider = media.slider
pad = slider.handle_pad()
print("slider", slider.width(), "x", slider.height(), "pad", round(pad, 2))
assert pad < slider.height() / 2.0, (pad, slider.height())

problems = []
previews = []

for state in ("idle", "hover", "grabbed"):
    slider.set_active(state == "grabbed")
    slider._hover = state == "hover"
    QTest.qWait(260)
    slider.update()
    QTest.qWait(30)

    for label, ratio in (("start", 0.0), ("middle", 0.5), ("end", 1.0)):
        if ratio == 0.0:
            value = 0
        elif ratio == 1.0:
            value = slider.maximum()
        else:
            value = slider.maximum() // 2
        blocked = slider.blockSignals(True)
        slider.setValue(value)
        slider.blockSignals(blocked)
        slider.update()
        QTest.qWait(20)

        image = slider_crop(media)
        points = handle_pixels(image)
        if not points:
            problems.append(f"{state}/{label}: no handle pixels")
            continue

        xs = [point[0] for point in points]
        ys = [point[1] for point in points]
        left, right = min(xs), max(xs)
        top, bottom = min(ys), max(ys)
        center = (left + right) / 2.0
        expected = (
            pad
            if ratio == 0.0
            else (slider.width() - pad if ratio == 1.0 else slider.width() / 2.0)
        )
        print(
            f"{state:8s} {label:6s} value={value:6d} "
            f"handle x {left}..{right} y {top}..{bottom} "
            f"center {center:.2f} (expect {expected:.2f}) "
            f"edge spans L{column_span(points, left)} R{column_span(points, right)} "
            f"T{row_span(points, top)} B{row_span(points, bottom)}"
        )

        if left < 1 or right > image.width() - 2:
            problems.append(f"{state}/{label}: touches a side edge ({left}..{right})")
        if top < 1 or bottom > image.height() - 2:
            problems.append(f"{state}/{label}: touches top/bottom ({top}..{bottom})")
        if abs(center - expected) > 1.5:
            problems.append(f"{state}/{label}: centre {center} != {expected}")

        # A clipped circle would show a long flat chord on its outer edge.
        limit = max(8, int((bottom - top) * 0.6))
        if column_span(points, left) > limit or column_span(points, right) > limit:
            problems.append(f"{state}/{label}: flat vertical side")
        if row_span(points, top) > limit or row_span(points, bottom) > limit:
            problems.append(f"{state}/{label}: flat horizontal side")

        if ratio == 0.0:
            previews.append([state, image, None])
        elif ratio == 1.0 and previews and previews[-1][1] is not None:
            previews[-1][2] = image

slider.set_active(False)
media._finish_seek()
QTest.qWait(260)

# 8x crops of the left and right extremes, one row per state.
crops = []
for state, start_image, end_image in previews:
    left_crop = start_image.copy(0, 0, 24, start_image.height())
    right_crop = end_image.copy(end_image.width() - 24, 0, 24, end_image.height())
    crops.append((state, left_crop, right_crop))

canvas = QImage(
    2 * 24 * 8 + 16,
    len(crops) * (18 * 8 + 8),
    QImage.Format.Format_ARGB32,
)
canvas.fill(Qt.GlobalColor.white)
painter = QPainter(canvas)
y = 0
for _state, left_crop, right_crop in crops:
    painter.drawImage(
        0,
        y,
        left_crop.scaled(
            24 * 8,
            18 * 8,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.FastTransformation,
        ),
    )
    painter.drawImage(
        24 * 8 + 16,
        y,
        right_crop.scaled(
            24 * 8,
            18 * 8,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.FastTransformation,
        ),
    )
    y += 18 * 8 + 8
painter.end()
canvas.save(f"{OUT}\\slider_edges_8x.png")

media.close()
if problems:
    print("PROBLEMS:")
    for problem in problems:
        print(" -", problem)
    raise SystemExit(1)
print("HANDLE CLIPPING CHECK PASSED")
