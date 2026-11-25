from __future__ import annotations

import json
import logging
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Dict

from .theme import clamp_opacity

APP_NAME = "DesktopOverlay"
APP_VERSION = "1.7.2"

# Ordered legacy dock keys and their display names. Used once to migrate the
# old ``apps``/``app_fallbacks`` schema into editable ``dock_items``.
DOCK_LABELS = {
    "browser": "Браузер",
    "steam": "Steam",
    "discord": "Discord",
    "explorer": "Проводник",
    "terminal": "Терминал",
}

WIDGET_KEYS = ("clock", "system", "media", "dock", "notes")


def app_dir() -> Path:
    """Directory where editable data files live (next to exe when frozen)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def data_file(relative: str | Path) -> Path:
    """Resolve a bundled or user data file next to the exe or in the bundle."""

    path = Path(os.path.expandvars(os.path.expanduser(str(relative))))
    if path.is_absolute():
        return path
    local = app_dir() / path
    if local.exists():
        return local
    bundle_root = getattr(sys, "_MEIPASS", None)
    if bundle_root:
        bundled = Path(bundle_root) / path
        if bundled.exists():
            return bundled
    return local


DEFAULT_CONFIG: Dict[str, Any] = {
    "apps": {
        "browser": {
            "path": r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            "args": [],
        },
        "steam": {
            "path": r"C:\Program Files (x86)\Steam\steam.exe",
            "args": [],
        },
        "discord": {
            "path": r"%LOCALAPPDATA%\Discord\Update.exe",
            "args": ["--processStart", "Discord.exe"],
            "window_process": ["Discord.exe"],
        },
        "explorer": {"path": "explorer.exe", "args": []},
        "terminal": {"path": "powershell.exe", "args": []},
    },
    "app_fallbacks": {
        "browser": [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        ],
        "steam": [r"C:\Program Files\Steam\steam.exe"],
        "discord": [r"%LOCALAPPDATA%\Discord\Discord.exe"],
        "terminal": ["powershell.exe", "cmd.exe"],
    },
    "disk_warning_gb": 10,
    "system_interval_ms": 1500,
    "media_interval_ms": 500,
    "font_family": "Segoe UI",
    "notes_file": "notes.txt",
    "autostart": False,
    "visible_widgets": {key: True for key in WIDGET_KEYS},
    "appearance": {
        "theme": "dark",
        "opacity": 0.8,
        "accent": "#8AB4F8",
    },
    # Set a value to "" to disable a single global hotkey.
    "hotkeys": {
        "toggle_overlay": "Ctrl+Alt+O",
        "toggle_lock": "Ctrl+Alt+L",
        "reset_layout": "Ctrl+Alt+Shift+R",
        "media_toggle": "Ctrl+Alt+Space",
        "media_next": "Ctrl+Alt+Right",
        "media_previous": "Ctrl+Alt+Left",
    },
}


def _merge(defaults: Dict[str, Any], user: Dict[str, Any]) -> Dict[str, Any]:
    result = dict(defaults)
    for key, value in (user or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = value
    return result


# Fresh installs start with a small, neutral dock. Extra apps can be added
# from the tray menu; the list is stored in config.json.
DEFAULT_DOCK_ITEMS = (
    {
        "id": "browser",
        "name": "Браузер",
        "path": r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        "args": [],
    },
    {"id": "explorer", "name": "Проводник", "path": "explorer.exe", "args": []},
    {"id": "terminal", "name": "Терминал", "path": "powershell.exe", "args": []},
)


def _migrate_dock_items(
    data: Dict[str, Any], user: Dict[str, Any]
) -> list[Dict[str, Any]]:
    """Build the editable dock list, keeping legacy and fresh installs apart."""

    saved = user.get("dock_items") if isinstance(user, dict) else None
    if isinstance(saved, list) and saved:
        return [dict(item) for item in saved if isinstance(item, dict)]

    legacy = (
        isinstance(user, dict)
        and any(user.get(key) for key in ("apps", "app_fallbacks"))
    )
    if not legacy:
        return [dict(item) for item in DEFAULT_DOCK_ITEMS]

    apps = data.get("apps") or {}
    fallbacks = data.get("app_fallbacks") or {}
    items: list[Dict[str, Any]] = []
    for key, name in DOCK_LABELS.items():
        entry = dict((apps.get(key) or {}) if isinstance(apps, dict) else {})
        path = str(entry.get("path", "") or "")
        if not path and isinstance(fallbacks, dict):
            for candidate in fallbacks.get(key, []) or []:
                if str(candidate).strip():
                    path = str(candidate)
                    break
        item: Dict[str, Any] = {
            "id": key,
            "name": name,
            "path": path,
            "args": [str(arg) for arg in (entry.get("args") or [])],
        }
        for optional in ("window_process", "window_title", "icon", "icon_scale"):
            value = entry.get(optional)
            if value:
                item[optional] = value
        items.append(item)
    return items


class Config:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (app_dir() / "config.json")
        self.data: Dict[str, Any] = {}
        self.warning = ""
        self.load()

    def load(self) -> Dict[str, Any]:
        self.warning = ""
        user: Dict[str, Any] = {}
        if not self.path.exists():
            bundle_root = getattr(sys, "_MEIPASS", None)
            if bundle_root:
                bundled = Path(bundle_root) / "config.json"
                if bundled.exists():
                    try:
                        self.path.write_text(
                            bundled.read_text(encoding="utf-8"), encoding="utf-8"
                        )
                    except OSError:
                        pass
        if self.path.exists():
            try:
                text = self.path.read_text(encoding="utf-8")
            except OSError as exc:
                self.warning = (
                    f"Не удалось прочитать {self.path.name}: {exc}. "
                    "Загружены значения по умолчанию."
                )
                logging.warning(self.warning)
            else:
                try:
                    parsed = json.loads(text)
                except json.JSONDecodeError as exc:
                    self._quarantine(f"строка {exc.lineno}: {exc.msg}")
                else:
                    if isinstance(parsed, dict):
                        user = parsed
                    else:
                        self._quarantine("ожидался JSON-объект")
        self.data = _merge(DEFAULT_CONFIG, user)
        self.data["dock_items"] = _migrate_dock_items(self.data, user)
        self.save()
        return self.data

    def _quarantine(self, reason: str) -> None:
        """Keep a broken config as ``*.bad`` instead of overwriting it silently."""

        backup = self.path.with_name(self.path.name + ".bad")
        saved = ""
        try:
            shutil.copy2(self.path, backup)
            saved = f"Копия сохранена в {backup.name}."
        except OSError as exc:
            logging.warning("Не удалось сохранить копию %s: %s", backup, exc)
        self.warning = (
            f"{self.path.name} повреждён ({reason}). "
            f"{saved} Загружены значения по умолчанию."
        ).strip()
        logging.warning(self.warning)

    def save(self) -> None:
        try:
            self.path.write_text(
                json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            pass

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    @property
    def apps(self) -> Dict[str, Any]:
        return self.data.get("apps", {})

    @property
    def dock_items(self) -> list[Dict[str, Any]]:
        items = self.data.get("dock_items")
        return list(items) if isinstance(items, list) else []

    def save_dock_items(self, items: list[Dict[str, Any]]) -> None:
        self.data["dock_items"] = [dict(item) for item in items]
        self.save()

    @property
    def disk_warning_gb(self) -> float:
        try:
            return float(self.data.get("disk_warning_gb", 10))
        except (TypeError, ValueError):
            return 10.0

    @property
    def system_interval_ms(self) -> int:
        try:
            return max(300, int(self.data.get("system_interval_ms", 1500)))
        except (TypeError, ValueError):
            return 1500

    @property
    def media_interval_ms(self) -> int:
        try:
            return max(200, int(self.data.get("media_interval_ms", 500)))
        except (TypeError, ValueError):
            return 500

    @property
    def font_family(self) -> str:
        return str(self.data.get("font_family", "Segoe UI"))

    @property
    def appearance(self) -> Dict[str, Any]:
        raw = self.data.get("appearance")
        return dict(raw) if isinstance(raw, dict) else {}

    @property
    def opacity_overrides(self) -> Dict[str, float]:
        """Per-card opacity levels; missing keys fall back to the global one."""

        raw = self.appearance.get("opacity_overrides")
        if not isinstance(raw, dict):
            return {}
        overrides: Dict[str, float] = {}
        for key in WIDGET_KEYS:
            level = clamp_opacity(raw.get(key, ""))
            if level is not None:
                overrides[key] = level
        return overrides

    def set_appearance(self, theme: str, opacity: float, accent: str) -> None:
        """Save global appearance while keeping per-card overrides intact."""

        state = self.appearance
        state.update({"theme": theme, "opacity": opacity, "accent": accent})
        overrides = self.opacity_overrides
        if overrides:
            state["opacity_overrides"] = overrides
        else:
            state.pop("opacity_overrides", None)
        self.data["appearance"] = state
        self.save()

    def set_opacity_override(self, key: str, value: float | None) -> None:
        """Set or clear one card's opacity override."""

        if key not in WIDGET_KEYS:
            return
        overrides = self.opacity_overrides
        if value is None:
            overrides.pop(key, None)
        else:
            level = clamp_opacity(value)
            if level is None:
                return
            overrides[key] = level
        state = self.appearance
        if overrides:
            state["opacity_overrides"] = overrides
        else:
            state.pop("opacity_overrides", None)
        self.data["appearance"] = state
        self.save()

    @property
    def hotkeys(self) -> Dict[str, str]:
        raw = self.data.get("hotkeys")
        if not isinstance(raw, dict):
            return {}
        return {
            str(action): str(sequence).strip()
            for action, sequence in raw.items()
            if isinstance(sequence, str) and str(sequence).strip()
        }

    @property
    def visible_widgets(self) -> Dict[str, bool]:
        raw = self.data.get("visible_widgets")
        state = {key: True for key in WIDGET_KEYS}
        if isinstance(raw, dict):
            for key in WIDGET_KEYS:
                if key in raw:
                    state[key] = bool(raw[key])
        return state

    def set_widget_visible(self, key: str, visible: bool) -> None:
        if key not in WIDGET_KEYS:
            return
        state = self.visible_widgets
        state[key] = bool(visible)
        self.data["visible_widgets"] = state
        self.save()
