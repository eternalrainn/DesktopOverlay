"""Regression test: no rectangular band/shadow around cards.

The card window keeps a 12 px transparent border so the rounded card can be
positioned without touching neighbouring widgets.  Nothing may be painted in
that border, otherwise the window rectangle becomes visible against the
wallpaper (the faint band users reported around every card).
"""

import sys

from pathlib import Path as _Path
ROOT = _Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication, QLabel

from overlay import theme
from overlay.widgets import CardWindow

app = QApplication([])
theme.set_palette("dark", 0.5, "#8FE3C0")

card = CardWindow("probe", {"x": 100, "y": 100, "w": 320, "h": 132}, lambda *a: None)
card.content.addWidget(QLabel("probe"))
card.show()
app.processEvents()


def check(label: str) -> None:
    assert card.card_background.graphicsEffect() is None, label
    image = card.grab().toImage().convertToFormat(QImage.Format.Format_ARGB32)
    width, height = image.width(), image.height()
    margin = 12

    ring_alpha = 0
    for y in range(height):
        for x in range(width):
            if (
                x < margin
                or y < margin
                or x >= width - margin
                or y >= height - margin
            ):
                ring_alpha = max(ring_alpha, image.pixelColor(x, y).alpha())
    assert ring_alpha == 0, f"{label}: transparent border painted (alpha {ring_alpha})"

    # The rounded corners must not leave a square patch of card background.
    corner = image.pixelColor(margin + 1, margin + 1).alpha()
    assert corner < 40, f"{label}: square corner patch (alpha {corner})"

    center = image.pixelColor(width // 2, height // 2).alpha()
    assert center > 90, f"{label}: card body missing (alpha {center})"
    print(f"{label}: clean border, rounded corners, card alpha {center}")


check("idle")
card._apply_drag_lift(1.0)
app.processEvents()
check("dragging")

card.close()
print("CARD EDGE TESTS PASSED")
