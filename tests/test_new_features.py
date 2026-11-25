"""Smoke test: neutral defaults, dock buttons, media volume UI and helpers."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from overlay.config import Config
from overlay.shell_link import resolve_shortcut
from overlay.volume import PlayerVolume, _normalize
from overlay.widgets import DockAppButton, DockWidget, MediaWidget

app = QApplication([])

# --- fresh config: neutral three-item dock, autostart off ------------------
config = Config(Path(tempfile.mkdtemp(prefix="new_features_")) / "config.json")
items = config.dock_items
print("dock items", len(items), [item.get("name") for item in items])
assert len(items) == 3, items
assert [item["id"] for item in items] == ["browser", "explorer", "terminal"], items
assert config.get("autostart") is False

# --- dock renders one button per app (the "+" lives outside this list) -----
dock = DockWidget(
    "dock",
    {"x": 0, "y": 0, "w": 372, "h": 90},
    lambda *_: None,
    config=config,
)
dock.show()
QTest.qWait(140)
buttons = dock.card.findChildren(DockAppButton)
print("dock buttons", len(buttons), [button.label_text for button in buttons])
# Three app buttons plus the "add app" button, which subclasses DockAppButton.
assert len(dock._app_buttons) == 3, dock._app_buttons
assert len(buttons) == 4, buttons
assert all(button.width() == 50 and button.height() == 50 for button in dock._app_buttons)

# --- volume controls appear only for an active track ----------------------
media = MediaWidget(
    "media",
    {"x": 0, "y": 0, "w": 460, "h": 132},
    lambda *_: None,
)
media.show()
assert not media.volume_slider.isEnabled()

media.set_track("Test Track", "Artist")
QTest.qWait(140)
assert media._has_track
media.set_volume(0.42)
print(
    "volume ui",
    media.volume_slider.isEnabled(),
    media.volume_slider.value(),
    media.volume_value.text(),
)
assert media.volume_slider.isEnabled()
assert media.volume_slider.value() == 42
assert media.volume_value.text() == "42%"

media.set_volume(None)
assert media.volume_value.text() == "\u2014"
assert not media.volume_slider.isEnabled()
media.close()
dock.close()

# --- shortcut resolution: optional, depends on Discord being installed ----
shortcut = Path(
    os.path.expandvars(
        r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\Discord.lnk"
    )
)
if shortcut.exists():
    target, args = resolve_shortcut(str(shortcut))
    print("lnk", target, args)
    assert target and target.casefold().endswith("discord.exe")
else:
    print("discord shortcut not installed, skipping")

# --- process-name normalization -------------------------------------------
assert _normalize(r"C:\path\chrome.exe%b{GUID}") == "chrome.exe"
assert _normalize("chrome.exe") == "chrome.exe"
print("normalize ok")

# --- player volume round-trip (skipped when no session/infrastructure) ----
volume = PlayerVolume()
source = "chrome.exe"
level = volume.current(source)
print("player volume", source, level)
changed = False
if level is not None:
    changed = volume.set_volume(source, round(level * 100))
    print("set volume ok", changed)
assert changed or level is None
volume.close()

print("NEW FEATURES TESTS PASSED")
