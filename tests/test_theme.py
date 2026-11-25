import os
import sys
import tempfile
from pathlib import Path

from pathlib import Path as _Path
ROOT = _Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from PyQt6.QtCore import QPoint
from PyQt6.QtGui import QColor, QImage, QPainter
from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest

app = QApplication(sys.argv)

from overlay.config import Config
from overlay.theme import (
    DEFAULT_ACCENT,
    DEFAULT_OPACITY,
    DEFAULT_THEME,
    normalize_appearance,
    palette,
    set_palette,
)
from overlay.widgets import (
    ClockWidget,
    DockWidget,
    MediaWidget,
    NotesWidget,
    SystemWidget,
)

import tempfile as _tempfile
SHOTS = Path(_tempfile.gettempdir()) / "desktop_overlay_theme_shots"
SHOTS.mkdir(exist_ok=True)


def luminance(color: QColor) -> float:
    return 0.2126 * color.redF() + 0.7152 * color.greenF() + 0.0722 * color.blueF()


def average_luminance(widget) -> float:
    shot = widget.grab()
    image = shot.toImage().convertToFormat(QImage.Format.Format_ARGB32)
    total = 0.0
    count = 0
    step_x = max(1, image.width() // 24)
    step_y = max(1, image.height() // 24)
    for y in range(0, image.height(), step_y):
        for x in range(0, image.width(), step_x):
            color = image.pixelColor(x, y)
            if color.alpha() < 8:
                continue
            total += luminance(color)
            count += 1
    return total / max(1, count)


# --- normalization ---------------------------------------------------------
assert normalize_appearance("nope", 0.1, "not-a-color") == (
    "dark",
    0.45,
    DEFAULT_ACCENT,
), normalize_appearance("nope", 0.1, "not-a-color")
assert normalize_appearance("light", 5, "#ffffff") == ("light", 1.0, "#ffffff")
assert normalize_appearance("dark", 0.5, "#8AB4F8") == ("dark", 0.5, "#8AB4F8")
assert normalize_appearance("dark", "bad", "#8AB4F8") == (
    "dark",
    DEFAULT_OPACITY,
    DEFAULT_ACCENT,
)
print("normalize ok")

# --- palette fields --------------------------------------------------------
dark = set_palette("dark", 0.8, "#8AB4F8")
assert dark.is_light is False
assert dark.text == "#F2F2F5"
assert dark.alpha == 204, dark.alpha
light = set_palette("light", 1.0, "#C3A6FF")
assert light.is_light is True
assert light.text == "#1B1B21"
assert dark.menu_background == (24, 24, 31)
assert light.menu_background == (250, 250, 253)
print("palette ok")

# --- build every card in both themes at several opacities -----------------
tmp = Path(tempfile.mkdtemp(prefix="theme_test_"))
config = Config(tmp / "config.json")
notes_path = tmp / "notes.txt"
notes_path.write_text("", encoding="utf-8")
args = dict(on_moved=lambda *values: None, font_family="Segoe UI")
geometries = {
    "clock": (40, 40, 320, 132),
    "system": (400, 40, 340, 124),
    "media": (40, 220, 460, 132),
    "dock": (40, 400, 372, 92),
    "notes": (560, 220, 300, 240),
}


def build() -> dict:
    clock = ClockWidget("clock", dict(zip(("x", "y", "w", "h"), geometries["clock"])), **args)
    system = SystemWidget(
        "system",
        dict(zip(("x", "y", "w", "h"), geometries["system"])),
        warning_gb=10,
        interval_ms=60000,
        **args,
    )
    media = MediaWidget("media", dict(zip(("x", "y", "w", "h"), geometries["media"])), **args)
    dock = DockWidget(
        "dock",
        dict(zip(("x", "y", "w", "h"), geometries["dock"])),
        config=config,
        notify=lambda *values: None,
        on_resized=lambda *values: None,
        **args,
    )
    notes = NotesWidget(
        "notes",
        dict(zip(("x", "y", "w", "h"), geometries["notes"])),
        notes_path=notes_path,
        **args,
    )
    return {
        "clock": clock,
        "system": system,
        "media": media,
        "dock": dock,
        "notes": notes,
    }


results = {}
for theme in ("dark", "light"):
    for opacity in (0.5, 0.6, 0.8, 1.0):
        set_palette(theme, opacity, DEFAULT_ACCENT)
        widgets = build()
        for name, widget in widgets.items():
            widget.show()
        QTest.qWait(80)
        for name, widget in widgets.items():
            current = palette()
            text_lum = luminance(QColor(current.text))
            if name == "media":
                # Accent fill is applied to the seek slider.
                assert "rgba(138, 180, 248, 220)" in widget.slider.styleSheet()
            handle = average_luminance(widget)
            shot = widget.grab()
            path = SHOTS / f"{theme}_{int(opacity * 100)}_{name}.png"
            shot.save(str(path))
            results[(theme, opacity, name)] = handle
            assert handle > 0.01 or name == "dock", (theme, opacity, name, handle)
            if theme == "dark":
                assert text_lum > 0.7, (theme, text_lum)
            else:
                assert text_lum < 0.3, (theme, text_lum)
        for widget in widgets.values():
            widget.close()
        QTest.qWait(30)
        print(f"{theme} {int(opacity * 100)}% ok", {
            name: round(value, 3) for (t, o, name), value in results.items()
            if (t, o) == (theme, opacity)
        })

# Light cards must be visibly brighter than dark cards at the same opacity.
for name in ("clock", "system", "media", "notes"):
    dark_value = results[("dark", 0.8, name)]
    light_value = results[("light", 0.8, name)]
    assert light_value > dark_value + 0.15, (name, dark_value, light_value)
print("theme brightness separation ok")

# --- live switching on one live instance ----------------------------------
set_palette("dark", 0.8, "#8AB4F8")
widgets = build()
live = widgets["clock"]
live.show()
QTest.qWait(60)
dark_before = average_luminance(live)
dark_text = live.time_label.styleSheet()
set_palette("light", 0.8, "#8FE3C0")
for widget in widgets.values():
    widget.apply_appearance()
QTest.qWait(60)
light_after = average_luminance(live)
light_text = live.time_label.styleSheet()
assert dark_text != light_text, (dark_text, light_text)
assert light_after > dark_before + 0.15, (dark_before, light_after)
print("live restyle ok", round(dark_before, 3), "->", round(light_after, 3))
for widget in widgets.values():
    widget.close()

# --- per-card opacity overrides -------------------------------------------
import re


def background_alpha(widget) -> int:
    match = re.search(
        r"rgba\(\s*\d+,\s*\d+,\s*\d+,\s*(\d+)\s*\)",
        widget.card_background.styleSheet(),
    )
    assert match is not None, widget.card_background.styleSheet()
    return int(match.group(1))


set_palette("dark", 0.5, DEFAULT_ACCENT)
clock_a = ClockWidget(
    "clock", dict(zip(("x", "y", "w", "h"), geometries["clock"])), **args
)
clock_b = ClockWidget(
    "clock", dict(zip(("x", "y", "w", "h"), geometries["clock"])), **args
)
clock_b.set_opacity_override(1.0)
clock_a.apply_appearance()
clock_b.apply_appearance()
assert abs(background_alpha(clock_a) - 128) <= 2, background_alpha(clock_a)
assert abs(background_alpha(clock_b) - 255) <= 2, background_alpha(clock_b)

# The tray's global level still moves cards that have no override.
set_palette("dark", 0.7, DEFAULT_ACCENT)
clock_a.apply_appearance()
clock_b.apply_appearance()
assert abs(background_alpha(clock_a) - 179) <= 2, background_alpha(clock_a)
assert abs(background_alpha(clock_b) - 255) <= 2, background_alpha(clock_b)

seen = []
clock_b.on_opacity_changed = lambda key, value: seen.append((key, value))
clock_b._choose_opacity(0.6)
assert clock_b._opacity_override == 0.6
assert seen == [("clock", 0.6)], seen
assert abs(background_alpha(clock_b) - 153) <= 2, background_alpha(clock_b)

clock_b.set_opacity_override(None)
clock_b.apply_appearance()
assert abs(background_alpha(clock_b) - 179) <= 2, background_alpha(clock_b)
clock_a.close()
clock_b.close()
QTest.qWait(20)
print("per-card opacity ok")

# --- neutral gray accents for the light theme -----------------------------
from overlay.theme import ACCENT_PRESETS

assert ("Серый", "#7D838C") in ACCENT_PRESETS
assert ("Тёмно-серый", "#474C55") in ACCENT_PRESETS
for slug, accent in (("gray", "#7D838C"), ("dark_gray", "#474C55")):
    set_palette("light", 0.8, accent)
    media = MediaWidget(
        "media",
        dict(zip(("x", "y", "w", "h"), geometries["media"])),
        **args,
    )
    media.show()
    QTest.qWait(60)
    color = QColor(accent)
    expected = (
        f"rgba({color.red()}, {color.green()}, {color.blue()}, 220)"
    )
    assert expected in media.slider.styleSheet(), (accent, media.slider.styleSheet())
    media.grab().save(str(SHOTS / f"light_80_media_{slug}.png"))
    media.close()
    QTest.qWait(20)
print("gray accents ok")

# --- volume glyph levels --------------------------------------------------
from overlay.widgets import VolumeGlyph

glyph = VolumeGlyph()
for level, expected in ((0.0, "mute"), (0.2, "low"), (0.5, "medium"), (1.0, "high")):
    glyph.set_level(level)
    assert glyph._level_key == expected, (level, glyph._level_key)
glyph.resize(16, 16)
glyph.show()
QTest.qWait(40)
assert not glyph.grab().toImage().isNull()
glyph.close()
print("volume glyph ok:", glyph._font_family)

# --- tray appearance menu -------------------------------------------------
from overlay.tray import TrayIcon

tray = TrayIcon(
    lambda value: None,
    lambda: None,
    lambda: None,
    None,
    False,
    visible_state={"clock": True, "system": True, "media": True, "dock": True, "notes": True},
    visibility_callback=lambda key, value: None,
    reset_callback=lambda: None,
    appearance={"theme": "dark", "opacity": 0.8, "accent": "#8AB4F8"},
    theme_callback=lambda value: None,
    opacity_callback=lambda value: None,
    accent_callback=lambda value: None,
    version="1.3.0",
)
assert tray._theme_actions["dark"].isChecked()
assert "#7D838C" in tray._accent_actions
assert "#474C55" in tray._accent_actions
tray.set_appearance("light", 0.8, "#474C55")
assert tray._theme_actions["light"].isChecked()
assert tray._opacity_actions[0.8].isChecked()
assert tray._accent_actions["#474C55"].isChecked()
tray.set_appearance("light", 0.6, "#FFC77D")
assert tray._theme_actions["light"].isChecked()
assert tray._opacity_actions[0.6].isChecked()
assert tray._accent_actions["#FFC77D"].isChecked()
tray.set_appearance("dark", 0.8, "#8AB4F8")
assert tray._theme_actions["dark"].isChecked()
assert tray._opacity_actions[0.8].isChecked()
tray.hide()
print("tray appearance menu ok")

# --- appearance config round-trip ----------------------------------------
raw = config.data["appearance"]
assert raw["theme"] == DEFAULT_THEME and raw["opacity"] == DEFAULT_OPACITY
config.data["appearance"] = {"theme": "light", "opacity": 0.9, "accent": "#FFC77D"}
config.save()
again = Config(tmp / "config.json")
assert again.appearance == {
    "theme": "light",
    "opacity": 0.9,
    "accent": "#FFC77D",
}, again.appearance
print("config appearance round-trip ok")

# --- per-card overrides survive appearance updates ------------------------
config.set_opacity_override("media", 1.0)
assert config.opacity_overrides == {"media": 1.0}, config.opacity_overrides
config.set_appearance("dark", 0.5, "#8FE3C0")
assert config.appearance["opacity_overrides"] == {"media": 1.0}
saved = Config(tmp / "config.json")
assert saved.opacity_overrides == {"media": 1.0}, saved.opacity_overrides
assert saved.appearance["theme"] == "dark"
saved.set_opacity_override("media", None)
assert saved.opacity_overrides == {}
assert "opacity_overrides" not in saved.appearance
reloaded = Config(tmp / "config.json")
assert reloaded.opacity_overrides == {}
print("per-card config round-trip ok")

print("ALL THEME TESTS PASSED")
print("shots in", SHOTS)
