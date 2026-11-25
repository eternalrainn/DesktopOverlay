from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path
from typing import Any, Dict

from PyQt6.QtCore import QPoint, QRect
from PyQt6.QtGui import QGuiApplication

WIDGET_KEYS = ("clock", "system", "media", "dock", "notes")


def default_layout(width: int, height: int) -> Dict[str, Any]:
    return {
        "clock": {"x": 40, "y": 36, "w": 320, "h": 132},
        "system": {"x": max(40, width - 40 - 340), "y": 36, "w": 340, "h": 124},
        "media": {
            "x": max(40, (width - 460) // 2),
            "y": max(40, height - 260),
            "w": 460,
            "h": 132,
        },
        "dock": {
            "x": max(40, (width - 372) // 2),
            "y": max(40, height - 132),
            "w": 372,
            "h": 90,
        },
        "notes": {
            "x": max(40, width - 40 - 300),
            "y": 190,
            "w": 300,
            "h": 240,
        },
        "locked": False,
    }


class Layout:
    """Widget geometry with screen-aware clamping and proportional reflow.

    Positions are still absolute pixels in layout.json, but the primary screen
    size is stored next to them. When the resolution or DPI changes, widgets
    keep the same relative anchor (left/center/right, top/bottom) instead of
    ending up off-screen.
    """

    def __init__(self, path: Path, screen) -> None:
        self.path = path
        self.screen = screen
        self.data: Dict[str, Any] = {}
        self.warning = ""
        self.load()

    # ---- persistence -----------------------------------------------------
    def load(self) -> None:
        self.warning = ""
        user: Dict[str, Any] = {}
        if self.path.exists():
            try:
                text = self.path.read_text(encoding="utf-8")
            except OSError as exc:
                self.warning = (
                    f"Не удалось прочитать {self.path.name}: {exc}. "
                    "Загружена раскладка по умолчанию."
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

        geo = self.screen.availableGeometry()
        defaults = self._defaults_for(geo)
        data: Dict[str, Any] = {"locked": bool(user.get("locked", False))}
        for key in WIDGET_KEYS:
            item = dict(defaults[key])
            entry = user.get(key)
            if isinstance(entry, dict):
                item.update(entry)
            for coord in ("x", "y", "w", "h"):
                try:
                    item[coord] = int(item[coord])
                except (TypeError, ValueError):
                    item[coord] = defaults[key][coord]
            data[key] = item
        data["screen"] = self._rect_dict(geo)
        self.data = data
        old = self._rect_from(user.get("screen"))
        self._fit_to_screen(geo, old)
        self.save()

    def _quarantine(self, reason: str) -> None:
        backup = self.path.with_name(self.path.name + ".bad")
        saved = ""
        try:
            shutil.copy2(self.path, backup)
            saved = f"Копия сохранена в {backup.name}."
        except OSError as exc:
            logging.warning("Не удалось сохранить копию %s: %s", backup, exc)
        self.warning = (
            f"{self.path.name} повреждён ({reason}). "
            f"{saved} Загружена раскладка по умолчанию."
        ).strip()
        logging.warning(self.warning)

    def save(self) -> None:
        try:
            self.path.write_text(
                json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            pass

    # ---- geometry --------------------------------------------------------
    @staticmethod
    def _defaults_for(geo: QRect) -> Dict[str, Any]:
        defaults = default_layout(geo.width(), geo.height())
        for key in WIDGET_KEYS:
            defaults[key]["x"] += geo.x()
            defaults[key]["y"] += geo.y()
        return defaults

    @staticmethod
    def _rect_dict(rect: QRect) -> Dict[str, int]:
        return {"x": rect.x(), "y": rect.y(), "w": rect.width(), "h": rect.height()}

    @staticmethod
    def _rect_from(value: Any) -> QRect | None:
        if not isinstance(value, dict):
            return None
        try:
            rect = QRect(
                int(value["x"]),
                int(value["y"]),
                int(value["w"]),
                int(value["h"]),
            )
        except (KeyError, TypeError, ValueError):
            return None
        if rect.width() <= 0 or rect.height() <= 0:
            return None
        return rect

    @staticmethod
    def _screen_rects() -> list[QRect]:
        rects = []
        for screen in QGuiApplication.screens():
            rect = screen.availableGeometry()
            if rect.width() > 0 and rect.height() > 0:
                rects.append(rect)
        return rects

    @classmethod
    def _clamp(cls, x: int, y: int, w: int, h: int) -> tuple[int, int, int, int]:
        rects = cls._screen_rects()
        if not rects:
            return x, y, w, h
        center = QPoint(x + w // 2, y + h // 2)
        target = next((rect for rect in rects if rect.contains(center)), None)
        if target is None:
            target = min(
                rects, key=lambda rect: (rect.center() - center).manhattanLength()
            )
        w = max(80, min(w, target.width()))
        h = max(60, min(h, target.height()))
        x = min(max(x, target.left()), target.right() - w + 1)
        y = min(max(y, target.top()), target.bottom() - h + 1)
        return x, y, w, h

    @staticmethod
    def _reanchor(pos: int, size: int, old_span: int, new_span: int) -> int:
        """Keep edge gaps, otherwise keep the relative position in free space."""

        threshold = int(old_span * 0.3)
        start_gap = pos
        end_gap = old_span - (pos + size)
        if start_gap <= threshold:
            return start_gap
        if end_gap <= threshold:
            return new_span - size - end_gap
        free_old = max(1, old_span - size)
        free_new = max(0, new_span - size)
        ratio = min(1.0, max(0.0, pos / free_old))
        return int(round(ratio * free_new))

    def _fit_to_screen(self, geo: QRect, old: QRect | None) -> None:
        resized = old is not None and old != geo
        for key in WIDGET_KEYS:
            item = self.data.get(key)
            if not isinstance(item, dict):
                continue
            x = int(item.get("x", 40))
            y = int(item.get("y", 40))
            w = int(item.get("w", 300))
            h = int(item.get("h", 120))

            # Only re-anchor widgets that used to sit on the primary screen.
            # Entries on a secondary monitor keep their global coordinates.
            if resized and old is not None and old.contains(
                QPoint(x + w // 2, y + h // 2)
            ):
                x = geo.x() + self._reanchor(
                    x - old.x(), w, old.width(), geo.width()
                )
                y = geo.y() + self._reanchor(
                    y - old.y(), h, old.height(), geo.height()
                )

            x, y, w, h = self._clamp(x, y, w, h)
            item.update({"x": x, "y": y, "w": w, "h": h})

        self.data["screen"] = self._rect_dict(geo)

    def reflow(self, screen) -> None:
        """Re-anchor everything after a monitor, resolution or DPI change."""

        self.screen = screen
        geo = screen.availableGeometry()
        old = self._rect_from(self.data.get("screen"))
        self._fit_to_screen(geo, old)
        self.save()
        logging.info(
            "Раскладка пересчитана под %sx%s", geo.width(), geo.height()
        )

    def reset(self, screen) -> None:
        """Return every widget to its default position on the current screen."""

        self.screen = screen
        geo = screen.availableGeometry()
        defaults = self._defaults_for(geo)
        for key in WIDGET_KEYS:
            item = dict(defaults[key])
            x, y, w, h = self._clamp(
                item["x"], item["y"], item["w"], item["h"]
            )
            item.update({"x": x, "y": y, "w": w, "h": h})
            self.data[key] = item
        self.data["screen"] = self._rect_dict(geo)
        self.save()
        logging.info("Раскладка сброшена к значениям по умолчанию")

    # ---- accessors -------------------------------------------------------
    def get(self, key: str) -> Dict[str, int]:
        return dict(self.data.get(key, {}))

    def set_position(self, key: str, x: int, y: int) -> None:
        if key not in self.data:
            return
        self.data[key]["x"] = int(x)
        self.data[key]["y"] = int(y)
        self.save()

    def set_geometry(self, key: str, x: int, y: int, w: int, h: int) -> None:
        if key not in self.data:
            return
        item = self.data[key]
        item.update(
            {"x": int(x), "y": int(y), "w": int(w), "h": int(h)}
        )
        self.save()

    @property
    def locked(self) -> bool:
        return bool(self.data.get("locked", False))

    def set_locked(self, value: bool) -> None:
        self.data["locked"] = bool(value)
        self.save()
