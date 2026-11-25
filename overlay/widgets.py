"""Translucent, draggable desktop cards."""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import time
import uuid
from collections import deque
from ctypes import wintypes
from pathlib import Path
from typing import Any, Callable, Dict

import psutil
from PyQt6.QtCore import (
    QDateTime,
    QEasingCurve,
    QElapsedTimer,
    QEvent,
    QFileInfo,
    QLocale,
    QParallelAnimationGroup,
    QPauseAnimation,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSequentialAnimationGroup,
    QSize,
    QTimer,
    QVariantAnimation,
    Qt,
    pyqtProperty,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QActionGroup,
    QColor,
    QFont,
    QFontDatabase,
    QFontMetrics,
    QGuiApplication,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QFileDialog,
    QFileIconProvider,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QProgressBar,
    QPushButton,
    QSlider,
    QStackedLayout,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
from .config import data_file
from .shell_link import resolve_shortcut
from .theme import (
    MAX_OPACITY,
    MIN_OPACITY,
    OPACITY_LEVELS,
    art_qss,
    card_background_qss,
    card_border_qss,
    menu_qss,
    notes_editor_qss,
    palette,
    rgba,
    slider_qss,
    tooltip_qss,
)
from .win_desktop import (
    focus_window,
    make_click_through,
    owner_of,
    place_after,
    prepare_overlay_window,
    prevent_activation,
    restore_and_focus,
    send_to_bottom,
    set_owner,
    visible_windows,
    wallpaper_workerw,
    window_process_id,
    window_title,
)

# ---- design tokens -------------------------------------------------------

CARD_PAD = 14


def _card_background_style(alpha: int | None = None) -> str:
    """Style for the filled backing frame. It has no children and no graphics
    effect, so the translucent fill stays inside its own rounded rect."""

    return card_background_qss(alpha)


def _card_border_style(border: int | None = None) -> str:
    """Style for the child-bearing card. It draws only the border above the
    backing frame and carries no QGraphicsEffect of its own."""

    return card_border_qss(border)


def muted_label_style(size: int = 11) -> str:
    return f"QLabel#muted {{ color: {palette().muted}; font-size: {size}px; }}"


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


class AnimatedButton(QPushButton):
    """A flat button with animated hover and press feedback."""

    round_shape = False

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFlat(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_LayoutUsesWidgetRect, True)
        self._hover_progress = 0.0
        self._press_progress = 0.0

        self._hover_animation = QPropertyAnimation(self, b"hover_progress", self)
        self._hover_animation.setDuration(130)
        self._hover_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._press_animation = QPropertyAnimation(self, b"press_progress", self)
        self._press_animation.setDuration(110)
        self._press_animation.setEasingCurve(QEasingCurve.Type.OutCubic)

    @pyqtProperty(float)
    def hover_progress(self) -> float:
        return self._hover_progress

    @hover_progress.setter
    def hover_progress(self, value: float) -> None:
        self._hover_progress = _clamp(float(value), 0.0, 1.0)
        self.update()

    @pyqtProperty(float)
    def press_progress(self) -> float:
        return self._press_progress

    @press_progress.setter
    def press_progress(self, value: float) -> None:
        self._press_progress = _clamp(float(value), 0.0, 1.0)
        self.update()

    def _animate(self, animation: QPropertyAnimation, target: float) -> None:
        animation.stop()
        animation.setStartValue(
            self._hover_progress
            if animation is self._hover_animation
            else self._press_progress
        )
        animation.setEndValue(target)
        animation.start()

    def enterEvent(self, event) -> None:  # noqa: N802
        super().enterEvent(event)
        self._animate(self._hover_animation, 1.0)

    def leaveEvent(self, event) -> None:  # noqa: N802
        super().leaveEvent(event)
        self._animate(self._hover_animation, 0.0)
        self._animate(self._press_animation, 0.0)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._animate(self._press_animation, 1.0)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._animate(self._press_animation, 0.0)
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        hover = self._hover_progress
        press = self._press_progress

        if self.round_shape:
            fill_alpha = int(20 + 42 * hover - 6 * press)
            border_alpha = int(24 + 38 * hover + 8 * press)
        else:
            fill_alpha = int(12 + 26 * hover - 4 * press)
            border_alpha = int(16 + 30 * hover + 10 * press)
        ink = QColor(*palette().on_card)
        pen_color = QColor(ink)
        pen_color.setAlpha(border_alpha)
        fill_color = QColor(ink)
        fill_color.setAlpha(max(4, fill_alpha))
        painter.setPen(pen_color)
        painter.setBrush(fill_color)
        # 44px circle inside a 50px hit area leaves room for the 1.12 hover
        # scale without clipping against the widget bounds.
        shape_rect = self.rect().adjusted(3, 3, -3, -3) if self.round_shape else self.rect().adjusted(1, 1, -1, -1)
        if self.round_shape:
            painter.drawEllipse(shape_rect)
        else:
            painter.drawRoundedRect(shape_rect, 8, 8)

        scale = (
            1.0 + 0.12 * hover - 0.06 * press
            if self.round_shape
            else 1.0 - 0.07 * press
        )
        if scale != 1.0:
            center = self.rect().center()
            painter.translate(center)
            painter.scale(scale, scale)
            painter.translate(-center)
        self.draw_content(painter, self.rect())
        painter.end()

    def draw_content(self, painter: QPainter, rect) -> None:
        """Subclasses paint their icon/text in the animated button body."""


def draw_media_icon(
    painter: QPainter, rect, kind: str, color: QColor
) -> None:
    """Small vector transport icons in the same monochrome style."""
    center = rect.center()
    cx, cy = center.x(), center.y()
    side = float(min(rect.width(), rect.height()))
    span = side * 0.34
    bar_width = max(2, round(side * 0.085))

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    path = QPainterPath()

    if kind in ("previous", "next"):
        # Previous: bar on the left, triangle pointing left.
        # Next: triangle pointing right, bar on the right.
        direction = -1.0 if kind == "previous" else 1.0
        bar_x = cx + direction * span * 0.75
        painter.drawRoundedRect(
            QRectF(bar_x - bar_width / 2, cy - span * 0.55, bar_width, span * 1.1),
            bar_width * 0.35,
            bar_width * 0.35,
        )
        tip_x = cx + direction * span * 0.35
        base_x = cx - direction * span * 0.45
        curve_x = base_x - direction * span * 0.1
        path.moveTo(tip_x, cy)
        path.lineTo(base_x, cy - span * 0.58)
        path.quadTo(curve_x, cy - span * 0.62, curve_x, cy - span * 0.42)
        path.lineTo(curve_x, cy + span * 0.42)
        path.quadTo(curve_x, cy + span * 0.62, base_x, cy + span * 0.58)
        path.closeSubpath()
    elif kind == "play":
        start_x = cx - span * 0.42
        path.moveTo(start_x, cy - span * 0.62)
        path.quadTo(start_x - span * 0.08, cy - span * 0.66, start_x + span * 0.12, cy - span * 0.42)
        path.lineTo(cx + span * 0.62, cy - span * 0.08)
        path.quadTo(cx + span * 0.72, cy, cx + span * 0.62, cy + span * 0.08)
        path.lineTo(start_x + span * 0.12, cy + span * 0.42)
        path.quadTo(start_x - span * 0.08, cy + span * 0.66, start_x, cy + span * 0.62)
        path.closeSubpath()
    elif kind == "pause":
        gap = span * 0.16
        width = span * 0.32
        painter.drawRoundedRect(
            QRectF(cx - gap - width, cy - span * 0.55, width, span * 1.1),
            width * 0.28,
            width * 0.28,
        )
        painter.drawRoundedRect(
            QRectF(cx + gap, cy - span * 0.55, width, span * 1.1),
            width * 0.28,
            width * 0.28,
        )
        return
    else:
        return

    painter.drawPath(path)


class MediaIconButton(AnimatedButton):
    def __init__(self, kind: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.kind = kind
        self._active = False

    def set_icon(self, kind: str) -> None:
        if kind != self.kind:
            self.kind = kind
            self.update()

    def set_active(self, active: bool) -> None:
        active = bool(active)
        if active != self._active:
            self._active = active
            self.update()

    def draw_content(self, painter: QPainter, rect) -> None:
        alpha = 235 if self.isEnabled() else 110
        if self._active and self.isEnabled():
            color = QColor(palette().accent)
            color.setAlpha(alpha)
        else:
            color = QColor(*palette().on_card)
            color.setAlpha(alpha)
        draw_media_icon(painter, rect, self.kind, color)


class VolumeGlyph(QLabel):
    """Crisp Windows volume glyph that follows the current volume level."""

    _GLYPHS = {
        "mute": "\uE74F",
        "low": "\uE993",
        "medium": "\uE994",
        "high": "\uE995",
    }
    _font_family: str | None = None

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(16, 16)
        self._level_key = "high"
        if VolumeGlyph._font_family is None:
            families = QFontDatabase.families()
            VolumeGlyph._font_family = (
                "Segoe MDL2 Assets"
                if "Segoe MDL2 Assets" in families
                else "Segoe UI Symbol"
            )
        self._glyph_font = QFont(VolumeGlyph._font_family)
        self._glyph_font.setPixelSize(14)
        self._glyph_font.setWeight(QFont.Weight.Normal)

    def set_level(self, level: float | None) -> None:
        if level is None:
            key = "high"
        else:
            try:
                value = _clamp(float(level), 0.0, 1.0)
            except (TypeError, ValueError):
                value = 1.0
            if value <= 0.001:
                key = "mute"
            elif value < 0.34:
                key = "low"
            elif value < 0.67:
                key = "medium"
            else:
                key = "high"
        if key != self._level_key:
            self._level_key = key
            self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        color = QColor(*palette().on_card)
        color.setAlpha(210 if self.isEnabled() else 90)
        painter.setPen(color)
        painter.setFont(self._glyph_font)
        painter.drawText(
            self.rect(),
            Qt.AlignmentFlag.AlignCenter,
            self._GLYPHS.get(self._level_key, self._GLYPHS["high"]),
        )
        painter.end()


class DockAppButton(AnimatedButton):
    """A circular dock icon with a small running indicator."""

    round_shape = False
    hovered = pyqtSignal(object)
    menuRequested = pyqtSignal(object, QPoint)

    # Visible disc is 42px inside a 50px hit area; the icon is the same size
    # as the disc and clipped to it.
    _TILE_SIDE = 42
    _ICON_SIDE = 42
    # Cache a 4x pixmap so the small hover scale is downsampled, not stretched.
    _ICON_CACHE_SIDE = 104
    _HIT_INSET = 3

    def __init__(
        self,
        item_id: str,
        icon: QIcon,
        label: str,
        parent: QWidget | None = None,
        icon_scale: float = 1.0,
    ) -> None:
        super().__init__(parent)
        self.item_id = item_id
        self.app_icon = icon
        self.label_text = label
        self.fallback_text = (label or "?")[:1].upper()
        self._icon_pixmap = self._prepare_icon(icon)
        self.icon_scale = min(1.5, max(0.5, float(icon_scale or 1.0)))
        self._running = False
        self._ghost = False
        self.setFixedSize(50, 50)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    @classmethod
    def _prepare_icon(cls, icon: QIcon) -> QPixmap:
        """Crop and scale an icon once, ignoring misleading shell DPI hints."""

        if icon.isNull():
            return QPixmap()
        pixmap = icon.pixmap(
            QSize(cls._ICON_CACHE_SIDE * 3, cls._ICON_CACHE_SIDE * 3),
            QIcon.Mode.Normal,
            QIcon.State.Off,
        )
        if pixmap.isNull():
            return QPixmap()

        # QFileIconProvider often returns a 256px pixmap tagged as ~52 logical
        # pixels. Scaling it without resetting DPR made the drawn icon 5px.
        pixmap.setDevicePixelRatio(1.0)
        image = pixmap.toImage().convertToFormat(QImage.Format.Format_ARGB32)
        left, top, right, bottom = image.width(), image.height(), -1, -1
        for y in range(image.height()):
            for x in range(image.width()):
                if image.pixelColor(x, y).alpha() > 8:
                    left = min(left, x)
                    top = min(top, y)
                    right = max(right, x)
                    bottom = max(bottom, y)
        if right < left or bottom < top:
            return QPixmap()
        image = image.copy(left, top, right - left + 1, bottom - top + 1)

        # Keep the whole glyph: pad the shorter axis instead of cropping it.
        # Explorer's folder and UWP logos survive intact, and every icon gets
        # the same square cache footprint.
        side = max(image.width(), image.height())
        canvas = QImage(side, side, QImage.Format.Format_ARGB32)
        canvas.fill(QColor(0, 0, 0, 0))
        painter = QPainter(canvas)
        painter.drawImage(
            (side - image.width()) // 2, (side - image.height()) // 2, image
        )
        painter.end()

        return QPixmap.fromImage(canvas).scaled(
            QSize(cls._ICON_CACHE_SIDE, cls._ICON_CACHE_SIDE),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )

    def draw_content(self, painter: QPainter, rect) -> None:
        if not self._icon_pixmap.isNull():
            painter.drawPixmap(
                QRectF(rect), self._icon_pixmap, QRectF(self._icon_pixmap.rect())
            )
            return
        self._draw_fallback(painter, rect)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        hover = self._hover_progress
        press = self._press_progress
        scale = 1.0 + 0.04 * hover - 0.03 * press
        center = QPointF(self.width() / 2.0, self.height() / 2.0 - 1.0)
        side = self._TILE_SIDE * scale
        tile = QRectF(center.x() - side / 2, center.y() - side / 2, side, side)

        fill_alpha = 0 if self._ghost else int(8 + 16 * hover - 4 * press)
        border_alpha = int(20 + 26 * hover + 6 * press)
        ink = QColor(*palette().on_card)
        fill_color = QColor(ink)
        fill_color.setAlpha(max(0, fill_alpha))
        pen_color = QColor(ink)
        pen_color.setAlpha(border_alpha)
        painter.setBrush(fill_color)
        pen = QPen(pen_color, 1)
        if self._ghost:
            pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.drawEllipse(tile)

        content_side = self._ICON_SIDE * scale * self.icon_scale
        content = QRectF(
            center.x() - content_side / 2,
            center.y() - content_side / 2,
            content_side,
            content_side,
        )
        clip = QPainterPath()
        clip.addEllipse(tile)
        painter.setClipPath(clip)
        self.draw_content(painter, content)
        painter.setClipping(False)

        if self._running:
            # A small accent pill under the tile reads as "running" without
            # adding a second icon or a background glow.
            pill_w, pill_h = 10.0, 2.4
            pill_y = self.height() - 2.6
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(palette().accent))
            painter.drawRoundedRect(
                QRectF(
                    center.x() - pill_w / 2,
                    pill_y - pill_h / 2,
                    pill_w,
                    pill_h,
                ),
                pill_h / 2,
                pill_h / 2,
            )
        painter.end()

    def set_running(self, running: bool) -> None:
        running = bool(running)
        if running != self._running:
            self._running = running
            self.update()

    def hitButton(self, pos) -> bool:  # noqa: N802
        """Only the visible round part of the button reacts to clicks."""

        rect = self.rect().adjusted(
            self._HIT_INSET, self._HIT_INSET, -self._HIT_INSET, -self._HIT_INSET
        )
        center = rect.center()
        radius_x, radius_y = rect.width() / 2.0, rect.height() / 2.0
        if radius_x <= 0 or radius_y <= 0:
            return False
        dx = pos.x() - center.x()
        dy = pos.y() - center.y()
        return (dx * dx) / (radius_x * radius_x) + (
            dy * dy
        ) / (radius_y * radius_y) <= 1.0

    def _draw_fallback(self, painter: QPainter, rect) -> None:
        font = QFont(self.font())
        font.setPointSize(16)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(235, 235, 242, 210))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.fallback_text)

    def enterEvent(self, event) -> None:  # noqa: N802
        super().enterEvent(event)
        self.hovered.emit(self)

    def leaveEvent(self, event) -> None:  # noqa: N802
        super().leaveEvent(event)
        self.hovered.emit(None)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        # globalPos() is already a QPoint in PyQt6; calling toPoint() on it
        # raises AttributeError inside this virtual handler, which aborts Qt.
        self.menuRequested.emit(self, event.globalPos())
        event.accept()


class DockAddButton(DockAppButton):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("__add__", QIcon(), "Добавить приложение", parent)
        self._ghost = True
        self.fallback_text = ""

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        # Right-click on "+" is a shortcut for the same file dialog.
        self.click()
        event.accept()

    def draw_content(self, painter: QPainter, rect) -> None:
        center_x = rect.x() + rect.width() / 2.0
        center_y = rect.y() + rect.height() / 2.0
        radius = 7.0
        color = QColor(*palette().on_card)
        color.setAlpha(190)
        painter.setPen(
            QPen(
                color,
                1.6,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
            )
        )
        painter.drawLine(
            QPointF(center_x - radius, center_y),
            QPointF(center_x + radius, center_y),
        )
        painter.drawLine(
            QPointF(center_x, center_y - radius),
            QPointF(center_x, center_y + radius),
        )


class DockTooltip(QLabel):
    """Mouse-transparent hover label pinned to the same desktop layer."""

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setStyleSheet(tooltip_qss())
        self.setWindowOpacity(0.0)
        self._animation = QPropertyAnimation(self, b"windowOpacity", self)
        self._animation.setDuration(120)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._generation = 0

    def apply_appearance(self) -> None:
        self.setStyleSheet(tooltip_qss())

    def show_for(self, text: str, anchor: QWidget) -> None:
        self._generation += 1
        self.setText(str(text or ""))
        self.adjustSize()
        position = anchor.mapToGlobal(QPoint(0, 0))
        self.move(
            position.x() + (anchor.width() - self.width()) // 2,
            position.y() - self.height() - 6,
        )
        if not self.isVisible():
            self.show()
            self._pin()
        self._animate_to(1.0)

    def hide_soon(self) -> None:
        if not self.isVisible():
            return
        self._generation += 1
        generation = self._generation
        self._animate_to(0.0)
        self._animation.finished.connect(
            lambda: self.hide() if generation == self._generation else None
        )

    def _animate_to(self, target: float) -> None:
        self._animation.stop()
        self._animation.setStartValue(float(self.windowOpacity()))
        self._animation.setEndValue(target)
        self._animation.start()

    def _pin(self) -> None:
        hwnd = int(self.winId())
        desktop = wallpaper_workerw()
        if desktop:
            if owner_of(hwnd) != desktop:
                set_owner(hwnd, desktop)
            make_click_through(hwnd)  # no activation, no topmost, mouse-transparent


class ShellIconCache:
    """Resolve icons from paths and shell:AppsFolder URIs, cached by key."""

    _SHGFI_ICON = 0x000000100
    _SHGFI_SMALLICON = 0x000000001
    _SHGFI_PIDL = 0x00400000

    class _SHFILEINFOW(ctypes.Structure):
        _fields_ = [
            ("hIcon", wintypes.HICON),
            ("iIcon", ctypes.c_int),
            ("dwAttributes", wintypes.DWORD),
            ("szDisplayName", wintypes.WCHAR * 260),
            ("szTypeName", wintypes.WCHAR * 80),
        ]

    def __init__(self) -> None:
        self._cache: Dict[str, QIcon] = {}
        self._provider = QFileIconProvider()

    def icon(self, path: str, args: list[str] | None = None, label: str = "") -> QIcon:
        shell_path = next(
            (
                str(arg)
                for arg in (args or [])
                if str(arg).lower().startswith("shell:appsfolder\\")
            ),
            "",
        )
        icon_path = "" if shell_path else self._process_start_path(path, args)
        icon_path = icon_path or path
        companion = "" if shell_path else self._companion_icon(icon_path)
        key = shell_path or companion or icon_path
        if key in self._cache:
            return self._cache[key]

        icon = QIcon()
        if shell_path:
            icon = self._from_shell_item(shell_path)
        if icon.isNull() and companion:
            icon = QIcon(companion)
        if icon.isNull() and icon_path:
            info = QFileInfo(icon_path)
            if info.exists():
                icon = self._provider.icon(info)

        self._cache[key] = icon
        return icon

    @staticmethod
    def _process_start_path(path: str, args: list[str] | None) -> str:
        """Discord's Update.exe launches the real app via --processStart."""

        values = [str(arg) for arg in (args or [])]
        for index, arg in enumerate(values):
            if arg.casefold() != "--processstart" or index + 1 >= len(values):
                continue
            target = os.path.expandvars(values[index + 1])
            if not os.path.isabs(target) and path:
                target = os.path.join(os.path.dirname(path), target)
            if QFileInfo(target).exists():
                return target
        return ""

    @staticmethod
    def _companion_icon(path: str) -> str:
        """Squirrel apps keep their real icon in app.ico next to the updater."""

        if not path:
            return ""
        directory = os.path.dirname(path)
        direct = os.path.join(directory, "app.ico")
        if QFileInfo(direct).exists():
            return direct
        try:
            versions = sorted(
                Path(directory).glob("app-*"),
                key=lambda item: item.name,
                reverse=True,
            )
        except OSError:
            return ""
        for version in versions:
            icon = version / "app.ico"
            if icon.exists():
                return str(icon)
        return ""

    def _from_shell_item(self, shell_path: str) -> QIcon:
        """Extract an AppsFolder icon synchronously through IShellItemImageFactory.

        WinRT's logo lookup needs asyncio, and creating any asyncio event loop
        inside the frozen PyInstaller build deadlocks in socketpair(). The
        shell image factory returns the same icon without an event loop.
        """

        class Guid(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

            def __init__(self, value: str) -> None:
                raw = uuid.UUID(value)
                super().__init__()
                self.Data1 = raw.time_low
                self.Data2 = raw.time_mid
                self.Data3 = raw.time_hi_version
                for index, byte in enumerate(raw.bytes[8:]):
                    self.Data4[index] = byte

        class Size(ctypes.Structure):
            _fields_ = [("cx", wintypes.LONG), ("cy", wintypes.LONG)]

        iid = Guid("{BCC18B79-BA16-442F-80C4-8A59C30C463B}")
        # SIIGBF_ICONONLY | SIIGBF_BIGGERSIZEOK
        flags = 0x4 | 0x1

        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        ole32 = ctypes.WinDLL("ole32", use_last_error=True)
        gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        ole32.CoInitialize.argtypes = [ctypes.c_void_p]
        ole32.CoInitialize.restype = ctypes.c_long
        ole32.CoUninitialize.argtypes = []
        shell32.SHCreateItemFromParsingName.argtypes = [
            wintypes.LPCWSTR,
            ctypes.c_void_p,
            ctypes.POINTER(Guid),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        shell32.SHCreateItemFromParsingName.restype = ctypes.c_long
        gdi32.DeleteObject.argtypes = [wintypes.HBITMAP]

        com_initialized = ole32.CoInitialize(None) == 0
        item = ctypes.c_void_p()
        bitmap = wintypes.HBITMAP()
        release = None
        try:
            hr = shell32.SHCreateItemFromParsingName(
                shell_path, None, ctypes.byref(iid), ctypes.byref(item)
            )
            if hr != 0 or not item.value:
                return QIcon()
            vtable = ctypes.cast(
                item, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
            ).contents
            get_image = ctypes.WINFUNCTYPE(
                ctypes.c_long,
                ctypes.c_void_p,
                Size,
                wintypes.DWORD,
                ctypes.POINTER(wintypes.HBITMAP),
            )(vtable[3])
            release = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vtable[2])
            hr = get_image(item, Size(44, 44), flags, ctypes.byref(bitmap))
            if hr != 0 or not bitmap.value:
                return QIcon()
            image = QImage.fromHBITMAP(int(bitmap.value))
            if image.isNull():
                return QIcon()
            return QIcon(QPixmap.fromImage(image))
        except (OSError, ValueError):
            return QIcon()
        finally:
            if release is not None and item.value:
                release(item)
            if bitmap.value:
                gdi32.DeleteObject(bitmap)
            if com_initialized:
                ole32.CoUninitialize()


class CardWindow(QWidget):
    """A frameless tool window that can be dragged and pinned to the desktop."""

    def __init__(
        self,
        key: str,
        geometry: Dict[str, int],
        on_moved: Callable[[str, int, int], None],
        font_family: str = "Segoe UI",
    ) -> None:
        super().__init__(None)
        self.key = key
        self._on_moved = on_moved
        self._drag_offset: QPoint | None = None
        self.locked = False
        self.font_family = font_family
        self.on_return_to_desktop: Callable[[], None] | None = None

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setGeometry(
            geometry.get("x", 40),
            geometry.get("y", 40),
            geometry.get("w", 300),
            geometry.get("h", 120),
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(0)

        # QStackedLayout ignores contents margins, so it lives inside a host
        # widget that the outer layout insets to leave a clean transparent
        # border around the rounded card.  The outer margin stays empty on
        # purpose: painting anything in it (a drop shadow, for example) makes
        # the window rectangle visible against the wallpaper.
        self.stack_host = QWidget(self)
        stack = QStackedLayout(self.stack_host)
        stack.setStackingMode(QStackedLayout.StackingMode.StackAll)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setSpacing(0)
        outer.addWidget(self.stack_host)

        # Filled, rounded backing frame.  It is a separate widget so the
        # border-only frame above can host the children without a graphics
        # effect (Qt effects on a child-bearing frame ghost the labels).
        self.card_background = QFrame(self)
        self.card_background.setObjectName("cardBackground")
        self.card_background.setAttribute(
            Qt.WidgetAttribute.WA_StyledBackground, True
        )
        self.card_background.setStyleSheet(_card_background_style())
        stack.addWidget(self.card_background)

        self.card = QFrame(self)
        self.card.setObjectName("card")
        self.card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.card.setStyleSheet(_card_border_style())
        stack.addWidget(self.card)
        self.card.raise_()

        self.content = QVBoxLayout(self.card)
        self.content.setContentsMargins(CARD_PAD, 12, CARD_PAD, 12)
        self.content.setSpacing(4)

        self._base_margins = self.content.getContentsMargins()
        self._drag_lift = 0.0
        self._opacity_override: float | None = None
        self.on_opacity_changed: Callable[[str, float | None], None] | None = None
        self._lift_animation = QVariantAnimation(self)
        self._lift_animation.setDuration(180)
        self._lift_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._lift_animation.valueChanged.connect(self._apply_drag_lift)

    def _apply_drag_lift(self, value: Any) -> None:
        lift = _clamp(float(value or 0.0), 0.0, 1.0)
        current = palette()
        self._drag_lift = lift
        base_opacity = (
            current.opacity
            if self._opacity_override is None
            else self._opacity_override
        )
        base_alpha = int(round(255 * base_opacity))
        self.card_background.setStyleSheet(
            _card_background_style(alpha=int(base_alpha + 22 * lift))
        )
        self.card.setStyleSheet(
            _card_border_style(border=int(current.border_alpha + 30 * lift))
        )
        left, top, right, bottom = self._base_margins
        inset = int(round(2 * lift))
        self.content.setContentsMargins(
            max(0, left - inset),
            max(0, top - inset),
            max(0, right - inset),
            max(0, bottom - inset),
        )

    def apply_appearance(self) -> None:
        """Re-apply theme colors after a live theme or opacity change."""

        self._apply_drag_lift(self._drag_lift)
        self._restyle()

    def set_opacity_override(self, value: float | None) -> None:
        """Use a card-specific opacity instead of the global default."""

        if value is None:
            self._opacity_override = None
        else:
            try:
                self._opacity_override = _clamp(
                    float(value), MIN_OPACITY, MAX_OPACITY
                )
            except (TypeError, ValueError):
                self._opacity_override = None
        self._apply_drag_lift(self._drag_lift)

    def _choose_opacity(self, value: float | None) -> None:
        self.set_opacity_override(value)
        if self.on_opacity_changed is not None:
            self.on_opacity_changed(self.key, self._opacity_override)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        menu = QMenu(self.card)
        menu.setStyleSheet(menu_qss())
        opacity_menu = menu.addMenu("Прозрачность карточки")
        group = QActionGroup(menu)
        group.setExclusive(True)
        current = (
            palette().opacity
            if self._opacity_override is None
            else self._opacity_override
        )
        for level in OPACITY_LEVELS:
            action = opacity_menu.addAction(f"{int(round(level * 100))}%")
            action.setCheckable(True)
            action.setChecked(abs(level - current) < 0.01)
            action.triggered.connect(
                lambda _checked=False, value=level: self._choose_opacity(value)
            )
            group.addAction(action)
        if self._opacity_override is not None:
            menu.addSeparator()
            reset = menu.addAction("Как у остальных карточек")
            reset.triggered.connect(lambda: self._choose_opacity(None))
        menu.exec(event.globalPos())
        event.accept()

    def _restyle(self) -> None:
        """Subclasses refresh their own theme-dependent label styles."""

    def _animate_drag_lift(self, target: float) -> None:
        self._lift_animation.stop()
        self._lift_animation.setStartValue(self._drag_lift)
        self._lift_animation.setEndValue(target)
        self._lift_animation.start()

    def set_locked(self, value: bool) -> None:
        self.locked = bool(value)

    def _activate_on_click(self) -> bool:
        """Subclasses that need keyboard focus (notes) return False."""
        return True

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        prepare_overlay_window(int(self.winId()))

    def return_to_desktop_layer(self) -> None:
        hwnd = int(self.winId())
        prevent_activation(hwnd, True)
        if self.on_return_to_desktop is not None:
            self.on_return_to_desktop()
        else:
            send_to_bottom(hwnd)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self.locked or event.button() != Qt.MouseButton.LeftButton:
            return
        target = QApplication.widgetAt(event.globalPosition().toPoint())
        if isinstance(target, (QAbstractButton, QTextEdit, QSlider)):
            return
        self._drag_offset = event.globalPosition().toPoint() - self.pos()
        self._animate_drag_lift(1.0)
        event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is None:
            return
        self.move(event.globalPosition().toPoint() - self._drag_offset)
        event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is None:
            return
        self._drag_offset = None
        self._animate_drag_lift(0.0)
        self._on_moved(self.key, self.x(), self.y())
        event.accept()


class RootWindow(QWidget):
    """Full-screen transparent base layer; clicks pass through to the desktop."""

    def __init__(self, screen) -> None:
        super().__init__(None)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setGeometry(screen.geometry())

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        make_click_through(int(self.winId()))


class ClockWidget(CardWindow):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.content.setContentsMargins(16, 12, 16, 12)
        self.time_label = QLabel("00:00:00")
        self.time_label.setObjectName("clockTime")
        time_font = QFont(self.font_family, 44, QFont.Weight.Light)
        time_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1)
        self.time_label.setFont(time_font)
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        self.date_label = QLabel("—")
        self.date_label.setObjectName("muted")
        date_font = QFont(self.font_family, 12, QFont.Weight.Normal)
        date_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.3)
        self.date_label.setFont(date_font)

        self.content.addWidget(self.time_label)
        self.content.addWidget(self.date_label)
        self._restyle()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self.update_time)
        self.update_time()
        self._timer.start(1000)

    def _restyle(self) -> None:
        self.time_label.setStyleSheet(
            f"QLabel#clockTime {{ color: {palette().text}; }}"
        )
        self.date_label.setStyleSheet(muted_label_style(12))

    def update_time(self) -> None:
        now = QDateTime.currentDateTime()
        self.time_label.setText(now.toString("HH:mm:ss"))
        locale = QLocale(QLocale.Language.Russian, QLocale.Country.Russia)
        self.date_label.setText(locale.toString(now.date(), "dddd, d MMMM yyyy"))


class Sparkline(QWidget):
    """A tiny monochrome history graph for a single metric.

    History is kept in a bounded deque so an always-running card cannot grow
    without limit. The scale is either fixed (CPU/RAM percentages) or derived
    from the recent peak (network throughput).
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        capacity: int = 40,
        fixed_max: float | None = None,
        min_max: float = 1.0,
    ) -> None:
        super().__init__(parent)
        self._values: deque[float] = deque(maxlen=max(2, int(capacity)))
        self._fixed_max = fixed_max
        self._min_max = max(1e-9, float(min_max))
        self._line = QColor()
        self._fill = QColor()
        self.apply_appearance()
        self.setFixedHeight(14)
        self.setMinimumWidth(48)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def add(self, value: float) -> None:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return
        if number != number:  # NaN guard
            return
        self._values.append(max(0.0, number))
        self.update()

    def values(self) -> list[float]:
        return list(self._values)

    def clear(self) -> None:
        self._values.clear()
        self.update()

    def apply_appearance(self) -> None:
        ink = QColor(*palette().on_card)
        self._line = QColor(ink)
        self._line.setAlpha(205)
        self._fill = QColor(ink)
        self._fill.setAlpha(58)
        self.update()

    def _upper(self) -> float:
        if self._fixed_max is not None:
            return max(1e-9, float(self._fixed_max))
        peak = max(self._values, default=0.0)
        return max(self._min_max, peak * 1.15)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        background = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        background_color = QColor(*palette().on_card)
        background_color.setAlpha(12)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(background_color)
        painter.drawRoundedRect(background, 3.0, 3.0)

        values = self._values
        if len(values) < 2:
            painter.end()
            return
        rect = QRectF(self.rect()).adjusted(3.0, 2.0, -3.0, -2.0)
        if rect.width() <= 1 or rect.height() <= 1:
            painter.end()
            return

        upper = self._upper()
        step = rect.width() / max(1, len(values) - 1)
        points = [
            QPointF(
                rect.left() + index * step,
                rect.bottom() - min(1.0, value / upper) * rect.height(),
            )
            for index, value in enumerate(values)
        ]

        path = QPainterPath(points[0])
        for point in points[1:]:
            path.lineTo(point)

        fill_path = QPainterPath(path)
        fill_path.lineTo(points[-1].x(), rect.bottom())
        fill_path.lineTo(points[0].x(), rect.bottom())
        fill_path.closeSubpath()

        gradient = QLinearGradient(0.0, rect.top(), 0.0, rect.bottom())
        gradient.setColorAt(0.0, self._fill)
        transparent = QColor(self._fill)
        transparent.setAlpha(0)
        gradient.setColorAt(1.0, transparent)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(gradient)
        painter.drawPath(fill_path)

        pen = QPen(self._line, 1.3)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._line)
        painter.drawEllipse(points[-1], 1.6, 1.6)
        painter.end()


class SystemWidget(CardWindow):
    BAR_STYLE = """
    QProgressBar {{
        border: 0;
        background: rgba(255, 255, 255, 22);
        border-radius: 2px;
        height: 4px;
        margin: 0;
    }}
    QProgressBar::chunk {{
        background: {color};
        border-radius: 2px;
    }}
    """
    LABEL_WIDTH = 54
    VALUE_WIDTH = 86

    def __init__(
        self, *args, warning_gb: float = 10.0, interval_ms: int = 1500, **kwargs
    ) -> None:
        super().__init__(*args, **kwargs)
        self.warning_gb = float(warning_gb)
        self._rows: Dict[str, Dict[str, Any]] = {}
        self._disk_warning: bool | None = None
        self._net_last: tuple[float, int, int] | None = None
        psutil.cpu_percent(None)

        rows = QVBoxLayout()
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(2)

        def make_row(key: str, title: str) -> QHBoxLayout:
            holder = QWidget(self.card)
            line = QHBoxLayout(holder)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(8)

            label = QLabel(title)
            label.setObjectName("muted")
            label.setFixedWidth(self.LABEL_WIDTH)
            label.setStyleSheet(muted_label_style(12))

            value = QLabel("—")
            value.setFixedWidth(self.VALUE_WIDTH)
            value.setAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
            value.setStyleSheet(self._value_style())

            self._rows[key] = {
                "row": holder,
                "line": line,
                "value": value,
                "label": label,
            }
            line.addWidget(label)
            rows.addWidget(holder)
            return line

        net_tip = "Скорость сети, МБ/с: ↓ вход, ↑ исход"
        for key, title in (("cpu", "CPU"), ("ram", "RAM"), ("net", "Сеть")):
            line = make_row(key, title)
            spark = Sparkline(
                self.card,
                fixed_max=100 if key != "net" else None,
                min_max=1.0,
            )
            line.addWidget(spark, 1)
            line.addWidget(self._rows[key]["value"])
            self._rows[key]["spark"] = spark
            if key == "net":
                self._rows[key]["label"].setToolTip(net_tip)
                self._rows[key]["value"].setToolTip(net_tip)

        disk_line = make_row("disk", "Диск C:")
        bar = QProgressBar(self.card)
        bar.setRange(0, 100)
        bar.setTextVisible(False)
        bar.setFixedHeight(4)
        bar.setStyleSheet(self._bar_style(False))
        disk_line.addWidget(bar, 1)
        disk_line.addWidget(self._rows["disk"]["value"])
        self._rows["disk"]["bar"] = bar

        self.content.addLayout(rows)
        self.update_stats()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self.update_stats)
        self._timer.start(max(300, int(interval_ms)))

    @staticmethod
    def _value_style() -> str:
        return f"QLabel {{ color: {palette().text_soft}; font-size: 12px; }}"

    @staticmethod
    def _bar_style(warning: bool) -> str:
        current = palette()
        color = current.warn if warning else rgba(current.on_card, 190)
        return SystemWidget.BAR_STYLE.format(color=color)

    def _restyle(self) -> None:
        current = palette()
        for key in ("cpu", "ram", "net"):
            row = self._rows.get(key)
            if row is None:
                continue
            row["label"].setStyleSheet(muted_label_style(12))
            row["value"].setStyleSheet(self._value_style())
            row["spark"].apply_appearance()
        disk_row = self._rows.get("disk")
        if disk_row is not None:
            disk_row["label"].setStyleSheet(muted_label_style(12))
            disk_row["value"].setStyleSheet(
                f"QLabel {{ color: "
                f"{current.warn if self._disk_warning else current.text_soft}; "
                f"font-size: 12px; }}"
            )
            disk_row["bar"].setStyleSheet(self._bar_style(bool(self._disk_warning)))

    def set_warning_gb(self, value: float) -> None:
        self.warning_gb = float(value)

    def set_interval(self, interval_ms: int) -> None:
        self._timer.setInterval(max(300, int(interval_ms)))

    def _network_speed(self) -> tuple[float, float]:
        """Return (download, upload) speed in MiB/s since the previous poll."""

        try:
            counters = psutil.net_io_counters()
        except (OSError, RuntimeError):
            return 0.0, 0.0
        now = time.monotonic()
        sent = int(getattr(counters, "bytes_sent", 0))
        recv = int(getattr(counters, "bytes_recv", 0))
        previous = self._net_last
        self._net_last = (now, sent, recv)
        if previous is None:
            return 0.0, 0.0
        elapsed = max(0.001, now - previous[0])
        down = max(0.0, (recv - previous[2]) / elapsed) / (1024 * 1024)
        up = max(0.0, (sent - previous[1]) / elapsed) / (1024 * 1024)
        return down, up

    def update_stats(self) -> None:
        cpu = psutil.cpu_percent(None)
        ram = psutil.virtual_memory().percent
        try:
            disk = psutil.disk_usage("C:\\")
        except OSError:
            disk = psutil.disk_usage("/")

        free_gb = disk.free / (1024 ** 3)
        total_gb = disk.total / (1024 ** 3)
        used_pct = disk.percent

        self._rows["cpu"]["value"].setText(f"{cpu:.0f}%")
        self._rows["cpu"]["spark"].add(cpu)

        self._rows["ram"]["value"].setText(f"{ram:.0f}%")
        self._rows["ram"]["spark"].add(ram)

        down, up = self._network_speed()
        net_row = self._rows["net"]
        net_row["value"].setText(f"↓{down:.1f} ↑{up:.1f}")
        net_row["spark"].add(down + up)
        net_row["value"].setToolTip(
            f"↓ {down:.2f} МБ/с · ↑ {up:.2f} МБ/с"
        )

        disk_row = self._rows["disk"]
        disk_row["value"].setText(f"{free_gb:.0f} / {total_gb:.0f} ГБ")
        disk_row["value"].setToolTip(
            f"Свободно {free_gb:.1f} ГБ из {total_gb:.0f} ГБ"
        )
        disk_row["bar"].setValue(int(min(100, max(0, used_pct))))
        warning = free_gb < self.warning_gb
        if warning != self._disk_warning:
            # Restyling on every poll caused needless repaints; only swap the
            # palette when the warning state actually flips.
            self._disk_warning = warning
            current = palette()
            text_color = current.warn if warning else current.text_soft
            disk_row["bar"].setStyleSheet(self._bar_style(warning))
            disk_row["value"].setStyleSheet(
                f"QLabel {{ color: {text_color}; font-size: 12px; }}"
            )
        disk_row["label"].setToolTip(
            f"Мало места: меньше {self.warning_gb:g} ГБ свободно"
            if warning
            else ""
        )


class GlowSlider(QSlider):
    """Horizontal slider whose handle glows while grabbed or hovered."""

    _TRACK = 5.0
    _HANDLE = 6.0
    _GRAB_GROW = 1.1
    _HOVER_GROW = 0.35
    _HALO_GROW = 0.7
    _PEN_GROW = 0.5
    _EDGE_GAP = 0.5

    def handle_pad(self) -> float:
        """Largest visual radius the handle can reach in any state.

        The handle centre travels inside ``[pad, width - pad]`` so neither
        the drawn circle, its border nor its halo can be cut by the widget
        edge at 0% or 100%.
        """

        return (
            self._HANDLE
            + self._GRAB_GROW
            + max(self._HALO_GROW, (1.0 + self._PEN_GROW) / 2.0)
            + self._EDGE_GAP
        )

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self._glow = 0.0
        self._active = False
        self._hover = False
        self._glow_animation = QPropertyAnimation(self, b"glow_progress", self)
        self._glow_animation.setDuration(150)
        self._glow_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.valueChanged.connect(lambda _value: self.update())
        self.rangeChanged.connect(lambda _lo, _hi: self.update())

    @pyqtProperty(float)
    def glow_progress(self) -> float:
        return self._glow

    @glow_progress.setter
    def glow_progress(self, value: float) -> None:
        self._glow = _clamp(float(value), 0.0, 1.0)
        self.update()

    def set_active(self, active: bool) -> None:
        """Grow and accent the handle while the user drags the slider."""

        active = bool(active)
        if active == self._active:
            return
        self._active = active
        self._glow_animation.stop()
        self._glow_animation.setStartValue(self._glow)
        self._glow_animation.setEndValue(1.0 if active else 0.0)
        self._glow_animation.start()

    def enterEvent(self, event) -> None:  # noqa: N802
        super().enterEvent(event)
        self._hover = True
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        super().leaveEvent(event)
        self._hover = False
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        width = float(self.width())
        height = float(self.height())
        if width <= 1 or height <= 1:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        enabled = self.isEnabled()
        glow = self._glow if enabled else 0.0
        hover = 1.0 if (self._hover and enabled) else 0.0

        low = float(self.minimum())
        high = float(self.maximum())
        span = high - low
        ratio = 0.0 if span <= 0 else _clamp((self.value() - low) / span, 0.0, 1.0)

        radius = (
            self._HANDLE
            + self._GRAB_GROW * glow
            + self._HOVER_GROW * hover * (1.0 - glow)
        )
        pad = self.handle_pad()
        center_x = pad + ratio * max(0.0, width - 2.0 * pad)
        center_y = height / 2.0

        ink = QColor(*palette().on_card)
        accent = QColor(palette().accent)
        groove = QColor(ink)
        groove.setAlpha(int((26 if enabled else 14)))
        filled = QColor(accent)
        filled.setAlpha(int((220 if enabled else 70)))

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(groove)
        track_left = pad
        track_width = max(self._TRACK, width - 2.0 * pad)
        painter.drawRoundedRect(
            QRectF(
                track_left,
                center_y - self._TRACK / 2.0,
                track_width,
                self._TRACK,
            ),
            self._TRACK / 2.0,
            self._TRACK / 2.0,
        )

        fill_width = max(0.0, center_x - track_left)
        if fill_width > 0.5:
            painter.setBrush(filled)
            painter.drawRoundedRect(
                QRectF(
                    track_left,
                    center_y - self._TRACK / 2.0,
                    fill_width,
                    self._TRACK,
                ),
                self._TRACK / 2.0,
                self._TRACK / 2.0,
            )

        if glow > 0.0:
            halo = QColor(accent)
            halo.setAlpha(int(52 * glow))
            painter.setBrush(halo)
            halo_radius = radius + self._HALO_GROW * glow
            painter.drawEllipse(
                QRectF(
                    center_x - halo_radius,
                    center_y - halo_radius,
                    2.0 * halo_radius,
                    2.0 * halo_radius,
                )
            )

        handle = QColor(255, 255, 255)
        if glow > 0.0:
            mix = 0.22 * glow
            handle = QColor(
                int(255 * (1.0 - mix) + accent.red() * mix),
                int(255 * (1.0 - mix) + accent.green() * mix),
                int(255 * (1.0 - mix) + accent.blue() * mix),
            )
        handle.setAlpha(255 if enabled else 150)
        painter.setBrush(handle)
        border = QColor(accent if glow > 0.05 else ink)
        border.setAlpha(int((70 + 170 * glow) if enabled else 36))
        painter.setPen(QPen(border, 1.0 + self._PEN_GROW * glow))
        painter.drawEllipse(
            QRectF(
                center_x - radius,
                center_y - radius,
                2.0 * radius,
                2.0 * radius,
            )
        )
        painter.end()


class MediaWidget(CardWindow):
    seekRequested = pyqtSignal(int)
    volumeRequested = pyqtSignal(str, int)  # source AUMID, percent for that player

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._seeking = False
        self._volume_dragging = False
        self._volume_guard = QElapsedTimer()
        self.current_source = ""
        self._duration_ms = 0
        self._has_track = False
        self._track_key: tuple[str, str] | None = None
        self._art_data: bytes | None = None
        self._art_size = 60
        self.content.setContentsMargins(CARD_PAD, 12, CARD_PAD, 12)
        self._base_margins = self.content.getContentsMargins()

        self.art_label = QLabel("♪", self.card)
        self.art_label.setObjectName("art")
        self.art_label.setFixedSize(self._art_size, self._art_size)
        self.art_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.art_label.setStyleSheet(art_qss())

        self.title_label = QLabel("Ничего не играет")
        self.title_label.setObjectName("mediaTitle")
        self.artist_label = QLabel("")
        self.artist_label.setObjectName("muted")

        self._art_effect = QGraphicsOpacityEffect(self.art_label)
        self.art_label.setGraphicsEffect(self._art_effect)
        self._title_effect = QGraphicsOpacityEffect(self.title_label)
        self.title_label.setGraphicsEffect(self._title_effect)
        self._artist_effect = QGraphicsOpacityEffect(self.artist_label)
        self.artist_label.setGraphicsEffect(self._artist_effect)
        self._fade_groups: Dict[str, QSequentialAnimationGroup] = {}

        controls = QHBoxLayout()
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(6)
        self.prev_button = MediaIconButton("previous", self.card)
        self.play_button = MediaIconButton("play", self.card)
        self.next_button = MediaIconButton("next", self.card)
        self.prev_button.setToolTip("Предыдущий трек")
        self.play_button.setToolTip("Пауза / воспроизведение")
        self.next_button.setToolTip("Следующий трек")
        for button in (self.prev_button, self.play_button, self.next_button):
            button.setFixedSize(32, 22)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            controls.addWidget(button)
        controls.addStretch(1)

        self.volume_glyph = VolumeGlyph(self.card)
        self.volume_slider = GlowSlider(self.card)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(100)
        self.volume_slider.setFixedSize(76, 18)
        self.volume_slider.setStyleSheet(slider_qss())
        self.volume_slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.volume_slider.setToolTip("Громкость плеера")
        self.volume_slider.setEnabled(False)
        self.volume_value = QLabel("—")
        self.volume_value.setObjectName("muted")
        self.volume_value.setFixedWidth(30)
        self.volume_value.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.volume_value.setStyleSheet(muted_label_style(11))
        controls.addWidget(self.volume_glyph)
        controls.addWidget(self.volume_slider)
        controls.addWidget(self.volume_value)
        self.volume_slider.sliderPressed.connect(self._volume_pressed)
        self.volume_slider.valueChanged.connect(self._volume_changed)
        self.volume_slider.sliderReleased.connect(self._volume_released)
        for widget in (self.volume_glyph, self.volume_slider, self.volume_value):
            widget.setVisible(False)

        info = QVBoxLayout()
        info.setContentsMargins(0, 0, 0, 0)
        info.setSpacing(1)
        info.addWidget(self.title_label)
        info.addWidget(self.artist_label)
        info.addLayout(controls)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(10)
        top.addWidget(self.art_label, 0, Qt.AlignmentFlag.AlignTop)
        top.addLayout(info, 1)
        self.content.addLayout(top)

        self.slider = GlowSlider(self.card)
        self.slider.setRange(0, 0)
        self.slider.setFixedHeight(18)
        self.slider.setStyleSheet(slider_qss())
        self.slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.slider.setToolTip("Перемотка")
        self.time_label = QLabel("00:00 / 00:00")
        self.time_label.setObjectName("muted")
        self.time_label.setStyleSheet(muted_label_style(11))
        self.time_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )

        progress = QHBoxLayout()
        progress.setContentsMargins(0, 0, 0, 0)
        progress.setSpacing(8)
        progress.addWidget(self.slider, 1)
        progress.addWidget(self.time_label, 0)
        self.content.addLayout(progress)

        self.slider.installEventFilter(self)

        self._playing = False
        self._position_ms = 0
        self._sync_position_ms = 0
        self._clock = QElapsedTimer()
        self._clock.start()
        self._seek_guard = QElapsedTimer()
        self._seek_target_ms: int | None = None
        self._progress_timer = QTimer(self)
        self._progress_timer.setInterval(100)
        self._progress_timer.timeout.connect(self._advance_progress)
        self._restyle()

    def _restyle(self) -> None:
        current = palette()
        self.art_label.setStyleSheet(art_qss())
        self.title_label.setStyleSheet(
            f"QLabel#mediaTitle {{ color: {current.text}; "
            "font-size: 13px; font-weight: 600; }}"
        )
        self.artist_label.setStyleSheet(muted_label_style(12))
        self.volume_value.setStyleSheet(muted_label_style(11))
        self.time_label.setStyleSheet(muted_label_style(11))
        style = slider_qss()
        self.volume_slider.setStyleSheet(style)
        self.slider.setStyleSheet(style)
        for button in (self.prev_button, self.play_button, self.next_button):
            button.update()

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self.slider:
            kind = event.type()
            if kind == QEvent.Type.MouseButtonPress:
                self._begin_seek()
                self._seek_from_x(event.position().x())
                return True
            if kind == QEvent.Type.MouseMove and self._seeking:
                self._seek_from_x(event.position().x())
                return True
            if kind == QEvent.Type.MouseButtonRelease and self._seeking:
                self._finish_seek()
                return True
        return super().eventFilter(obj, event)

    def _fade(
        self,
        key: str,
        effects: list[QGraphicsOpacityEffect],
        apply: Callable[[], None],
    ) -> None:
        previous = self._fade_groups.pop(key, None)
        if previous is not None:
            previous.stop()

        fade_out = QParallelAnimationGroup()
        for effect in effects:
            animation = QPropertyAnimation(effect, b"opacity")
            animation.setStartValue(float(effect.opacity()))
            animation.setEndValue(0.0)
            animation.setDuration(80)
            animation.setEasingCurve(QEasingCurve.Type.InCubic)
            fade_out.addAnimation(animation)
        fade_out.finished.connect(apply)

        fade_in = QParallelAnimationGroup()
        for effect in effects:
            animation = QPropertyAnimation(effect, b"opacity")
            animation.setStartValue(0.0)
            animation.setEndValue(1.0)
            animation.setDuration(140)
            animation.setEasingCurve(QEasingCurve.Type.OutCubic)
            fade_in.addAnimation(animation)

        sequence = QSequentialAnimationGroup(self)
        sequence.addAnimation(fade_out)
        sequence.addAnimation(QPauseAnimation(1))
        sequence.addAnimation(fade_in)
        sequence.finished.connect(lambda: self._fade_groups.pop(key, None))
        self._fade_groups[key] = sequence
        sequence.start()

    def _seek_from_x(self, x: float) -> None:
        # Match the painted track: the handle centre travels between the
        # padded extremes, so the handle stays under the pointer.
        pad = self.slider.handle_pad()
        travel = max(1.0, float(self.slider.width()) - 2.0 * pad)
        ratio = _clamp((float(x) - pad) / travel, 0.0, 1.0)
        value = int(self._duration_ms * ratio)
        blocked = self.slider.blockSignals(True)
        self.slider.setValue(value)
        self.slider.blockSignals(blocked)
        self._preview_seek(value)

    @staticmethod
    def _format_time(ms: int) -> str:
        total = max(0, int(ms)) // 1000
        return f"{total // 60:02d}:{total % 60:02d}"

    def _begin_seek(self) -> None:
        self._seeking = True
        self._progress_timer.stop()
        self.slider.set_active(True)

    def _preview_seek(self, value: int) -> None:
        self.time_label.setText(
            f"{self._format_time(value)} / {self._format_time(self._duration_ms)}"
        )

    def _finish_seek(self) -> None:
        value = int(self.slider.value())
        self._seeking = False
        self.slider.set_active(False)
        self._position_ms = value
        self._sync_position_ms = value
        self._seek_target_ms = value
        self._clock.restart()
        self._seek_guard.restart()
        self._update_position(value)
        self.seekRequested.emit(value)
        if self._playing and self._duration_ms > 0:
            self._progress_timer.start(100)

    def _update_position(self, value: int) -> None:
        self._position_ms = max(0, int(value))
        blocked = self.slider.blockSignals(True)
        self.slider.setRange(0, max(1, self._duration_ms))
        self.slider.setValue(min(self._position_ms, self._duration_ms))
        self.slider.blockSignals(blocked)
        self._preview_seek(self._position_ms)

    def _advance_progress(self) -> None:
        if not self._playing or self._seeking or self._duration_ms <= 0:
            return
        elapsed = max(0, self._clock.elapsed())
        value = min(self._duration_ms, self._sync_position_ms + elapsed)
        if value >= self._duration_ms:
            self._progress_timer.stop()
        self._update_position(value)

    # ---- player volume ---------------------------------------------------
    def _volume_pressed(self) -> None:
        # Only a real mouse press marks the slider as busy; relying on
        # valueChanged alone could leave the flag stuck after keyboard or
        # wheel input and freeze the polled icon forever.
        self._volume_dragging = True
        self.volume_slider.set_active(True)
        self._volume_guard.restart()

    def _volume_changed(self, value: int) -> None:
        # Covers drag moves, clicks on the groove, the wheel and the keyboard:
        # the glyph must follow the slider without waiting for the next poll.
        self._volume_guard.restart()
        self.volume_value.setText(f"{int(value)}%")
        self.volume_glyph.set_level(float(value) / 100.0)
        self.volumeRequested.emit(self.current_source, int(value))

    def _volume_released(self) -> None:
        self._volume_dragging = False
        self.volume_slider.set_active(False)
        self._volume_guard.restart()
        self.volume_glyph.set_level(float(self.volume_slider.value()) / 100.0)

    def set_source(self, source: str) -> None:
        self.current_source = str(source or "")
        self.volume_slider.setToolTip(
            f"Громкость плеера: {self.current_source}"
            if self.current_source
            else "Громкость плеера"
        )
        if not self.current_source:
            self.set_volume(None)

    def set_volume(self, level: float | None) -> None:
        if self._volume_dragging:
            return
        if self._volume_guard.isValid() and self._volume_guard.elapsed() < 180:
            return
        enabled = level is not None and self._has_track
        for widget in (self.volume_glyph, self.volume_slider, self.volume_value):
            widget.setVisible(enabled)
        self.volume_slider.setEnabled(enabled)
        self.volume_glyph.setEnabled(enabled)
        if not enabled:
            if self.volume_slider.value() != 0:
                blocked = self.volume_slider.blockSignals(True)
                self.volume_slider.setValue(0)
                self.volume_slider.blockSignals(blocked)
            if self.volume_value.text() != "—":
                self.volume_value.setText("—")
            return
        percent = int(round(_clamp(float(level), 0.0, 1.0) * 100))
        self.volume_glyph.set_level(float(level))
        if self.volume_slider.value() != percent:
            blocked = self.volume_slider.blockSignals(True)
            self.volume_slider.setValue(percent)
            self.volume_slider.blockSignals(blocked)
        text = f"{percent}%"
        if self.volume_value.text() != text:
            self.volume_value.setText(text)

    def set_track(self, title: str, artist: str) -> None:
        title = title or ""
        artist = artist or ""
        key = (title, artist)
        if key == self._track_key:
            return
        self._track_key = key
        self._seek_target_ms = None

        has_track = bool(title)
        self._has_track = has_track
        text = title or "Ничего не играет"
        tooltip = title or ""
        hint = artist if has_track else "Запусти любой плеер"

        def apply() -> None:
            metrics = QFontMetrics(self.title_label.font())
            available = max(120, self.card.width() - self._art_size - 64)
            self.title_label.setText(
                metrics.elidedText(text, Qt.TextElideMode.ElideRight, available)
            )
            self.title_label.setToolTip(tooltip)
            self.artist_label.setText(hint)
            for button in (self.prev_button, self.play_button, self.next_button):
                button.setEnabled(has_track)
            self.slider.setEnabled(has_track)
            if not has_track:
                self.time_label.setText("—")

        self._fade("text", [self._title_effect, self._artist_effect], apply)
        if not has_track:
            for widget in (self.volume_glyph, self.volume_slider, self.volume_value):
                widget.setVisible(False)

    def set_playing(self, playing: bool) -> None:
        playing = bool(playing)
        if playing == self._playing:
            return
        self._playing = playing
        self.play_button.set_icon("pause" if playing else "play")
        self.play_button.set_active(playing)
        if playing:
            self._sync_position_ms = self._position_ms
            self._clock.restart()
            if self._duration_ms > 0:
                self._progress_timer.start(100)
        else:
            self._progress_timer.stop()

    def _art_pixmap(self, data: bytes) -> QPixmap | None:
        image = QImage.fromData(data) if data else QImage()
        if image.isNull():
            return None

        size = self._art_size
        pixmap = QPixmap.fromImage(image).scaled(
            QSize(size, size),
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        if pixmap.width() > size or pixmap.height() > size:
            x = (pixmap.width() - size) // 2
            y = (pixmap.height() - size) // 2
            pixmap = pixmap.copy(x, y, size, size)

        rounded = QPixmap(size, size)
        rounded.fill(QColor(0, 0, 0, 0))
        painter = QPainter(rounded)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        path = QPainterPath()
        path.addRoundedRect(0, 0, size, size, 10, 10)
        painter.setClipPath(path)
        painter.drawPixmap(0, 0, pixmap)
        painter.end()
        return rounded

    def set_art(self, data: bytes) -> None:
        raw = bytes(data or b"")
        if raw == self._art_data:
            return
        self._art_data = raw
        pixmap = self._art_pixmap(raw)

        def apply() -> None:
            if pixmap is None:
                self.art_label.setPixmap(QPixmap())
                self.art_label.setText("♪")
            else:
                self.art_label.setText("")
                self.art_label.setPixmap(pixmap)

        self._fade("art", [self._art_effect], apply)

    def set_timeline(self, position_ms: int, duration_ms: int) -> None:
        duration = max(0, int(duration_ms))
        position = max(0, int(position_ms))
        if duration:
            position = min(position, duration)
        self._duration_ms = duration

        if self._seeking:
            self._preview_seek(int(self.slider.value()))
            return

        # A poll right after a manual seek can still carry the old position.
        # Compare with the seek target in both directions: a seek to the very
        # beginning makes the stale poll *ahead* of the local position, which
        # the old one-sided check let through.
        if self._seek_guard.isValid() and self._seek_target_ms is not None:
            if (
                self._seek_guard.elapsed() < 800
                and abs(position - self._seek_target_ms) > 1500
            ):
                self._update_position(self._position_ms)
                if self._playing and duration > 0:
                    self._progress_timer.start(100)
                else:
                    self._progress_timer.stop()
                return
            self._seek_target_ms = None

        # Every SMTC update re-anchors the local interpolation.
        self._sync_position_ms = position
        self._clock.restart()
        self._update_position(position)
        if self._playing and duration > 0:
            self._progress_timer.start(100)
        else:
            self._progress_timer.stop()


DOCK_ITEMS = (
    ("browser", "Браузер"),
    ("steam", "Steam"),
    ("discord", "Discord"),
    ("explorer", "Проводник"),
    ("terminal", "OpenCode"),
)


class DockWidget(CardWindow):
    def __init__(
        self,
        *args,
        config=None,
        notify: Callable[[str, str], None] | None = None,
        on_resized: Callable[[str, int, int, int, int], None] | None = None,
        **kwargs,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.config = config
        self.notify = notify or (lambda _title, _body: None)
        self._on_resized = on_resized
        self._fit_center: tuple[float, float] | None = None
        self._icons = ShellIconCache()
        self._tracked_buttons: list[tuple[DockAppButton, tuple[Any, ...]]] = []
        self._app_buttons: list[DockAppButton] = []
        self._drag_button: DockAppButton | None = None
        self._drag_start = QPoint()
        self._drag_active = False
        self._running_timer = QTimer(self)
        self._running_timer.setInterval(1500)
        self._running_timer.timeout.connect(self._update_running_indicators)
        self._running_timer.start()
        self.content.setContentsMargins(8, 8, 8, 8)
        self._base_margins = self.content.getContentsMargins()
        self.buttons_layout = QHBoxLayout()
        self.buttons_layout.setContentsMargins(0, 0, 0, 0)
        self.buttons_layout.setSpacing(6)
        self.buttons_layout.addStretch(1)
        self.content.addLayout(self.buttons_layout)
        self.tooltip = DockTooltip()
        if config is not None:
            self.rebuild(config)

    def rebuild(self, config) -> None:
        self.config = config
        self.tooltip.hide()
        self._tracked_buttons.clear()
        self._app_buttons.clear()
        self._drag_button = None
        self._drag_active = False
        # Remember the old centre: Qt grows the window to the right when a
        # new button raises the minimum width, so anchoring to it afterwards
        # would keep the one-sided jump. Re-centre against the old centre.
        center_x = self.x() + self.width() / 2.0
        center_y = self.y() + self.height() / 2.0
        if config is not None:
            interval = int(getattr(config, "system_interval_ms", 1500) or 1500)
            self._running_timer.setInterval(max(750, interval))
        while self.buttons_layout.count():
            item = self.buttons_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

        self.buttons_layout.addStretch(1)
        for raw in (config.dock_items if config is not None else []):
            item = dict(raw)
            name = str(item.get("name", "") or "Приложение")
            path, args = self._item_path(item)
            icon = self._custom_icon(item)
            if icon is None:
                icon = self._icons.icon(path or str(item.get("path", "")), args, name)
            try:
                icon_scale = float(item.get("icon_scale", 1.0) or 1.0)
            except (TypeError, ValueError):
                icon_scale = 1.0
            button = DockAppButton(
                str(item.get("id", "")), icon, name, self.card, icon_scale=icon_scale
            )
            button.dock_item = item
            button.installEventFilter(self)
            button.clicked.connect(
                lambda _checked=False, current=item: self._activate(current)
            )
            button.hovered.connect(self._on_hover)
            button.menuRequested.connect(self._show_menu)
            self.buttons_layout.addWidget(button)
            self._app_buttons.append(button)
            self._tracked_buttons.append(
                (button, self._window_rules(item, path, args))
            )

        add_button = DockAddButton(self.card)
        add_button.clicked.connect(self._add_app)
        add_button.hovered.connect(self._on_hover)
        self.buttons_layout.addWidget(add_button)
        self.buttons_layout.addStretch(1)
        self._update_running_indicators()
        self._schedule_fit(center_x, center_y)

    def _schedule_fit(self, center_x: float, center_y: float) -> None:
        """Fit after Qt has processed the layout request for the new buttons."""

        self._fit_center = (center_x, center_y)
        QTimer.singleShot(0, self._apply_fit)

    def restore_layout(self, geometry: Dict[str, int]) -> None:
        """Restore the stored centre and refit to the current button count.

        The dock is not user-resizable: its width follows the icons.  A saved
        x/y/w/h pair can therefore belong to an older icon count.  Reusing the
        old left edge would shift the whole dock sideways (the width change is
        one-sided), so keep the stored centre instead and let the fit recentre
        symmetrically.
        """

        try:
            center_x = float(geometry["x"]) + float(geometry["w"]) / 2.0
            center_y = float(geometry["y"]) + float(geometry["h"]) / 2.0
        except (KeyError, TypeError, ValueError):
            center_x = self.x() + self.width() / 2.0
            center_y = self.y() + self.height() / 2.0
        # Overrides any fit scheduled by rebuild(); its stale centre must not
        # win after a config reload restored a different layout.
        self._fit_center = (center_x, center_y)
        self._apply_fit()

    def _apply_fit(self) -> None:
        center = self._fit_center
        if center is None:
            return
        self._fit_center = None
        self._fit_to_items(*center)

    def _fit_to_items(self, center_x: float, center_y: float) -> None:
        """Resize the dock to its contents, keeping it centred on the old spot."""

        self.buttons_layout.invalidate()
        self.content.invalidate()
        outer = self.layout()
        if outer is not None:
            outer.invalidate()
            outer.activate()

        hint = self.minimumSizeHint()
        width = max(1, hint.width())
        height = max(1, hint.height())
        x = int(round(center_x - width / 2.0))
        y = int(round(center_y - height / 2.0))

        screen = QGuiApplication.screenAt(
            QPoint(int(round(center_x)), int(round(center_y)))
        ) or QGuiApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            width = min(width, geo.width())
            height = min(height, geo.height())
            x = min(max(x, geo.left()), geo.right() - width + 1)
            y = min(max(y, geo.top()), geo.bottom() - height + 1)

        self.setGeometry(x, y, width, height)
        if self._on_resized is not None:
            self._on_resized(self.key, x, y, width, height)

    # ---- drag reorder -----------------------------------------------------
    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if isinstance(obj, DockAppButton) and obj.item_id != "__add__":
            kind = event.type()
            if (
                kind == QEvent.Type.MouseButtonPress
                and event.button() == Qt.MouseButton.LeftButton
            ):
                self._drag_button = obj
                self._drag_start = event.globalPosition().toPoint()
                self._drag_active = False
            elif kind == QEvent.Type.MouseMove and obj is self._drag_button:
                if event.buttons() & Qt.MouseButton.LeftButton:
                    if not self._drag_active:
                        moved = event.globalPosition().toPoint() - self._drag_start
                        if moved.manhattanLength() >= QApplication.startDragDistance():
                            self._begin_drag(obj)
                    if self._drag_active:
                        self._reorder_to(obj, event.globalPosition().toPoint())
                        return True
            elif kind == QEvent.Type.MouseButtonRelease and obj is self._drag_button:
                if self._drag_active:
                    self._finish_drag(obj)
                    return True
                self._drag_button = None
                self._drag_active = False
        return super().eventFilter(obj, event)

    def _begin_drag(self, button: DockAppButton) -> None:
        self._drag_active = True
        button.setCursor(Qt.CursorShape.ClosedHandCursor)
        button.raise_()
        self.tooltip.hide()

    def _reorder_to(self, button: DockAppButton, global_pos: QPoint) -> None:
        if len(self._app_buttons) < 2:
            return
        local_x = self.card.mapFromGlobal(global_pos).x()
        others = [
            candidate for candidate in self._app_buttons if candidate is not button
        ]
        target = 0
        for candidate in others:
            if local_x > candidate.geometry().center().x():
                target += 1
        current = self._app_buttons.index(button)
        if target == current:
            return
        self.buttons_layout.removeWidget(button)
        self.buttons_layout.insertWidget(target + 1, button)
        self._app_buttons = others[:target] + [button] + others[target:]
        self.buttons_layout.activate()

    def _finish_drag(self, button: DockAppButton) -> None:
        self._drag_button = None
        self._drag_active = False
        button.setDown(False)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button._animate(button._press_animation, 0.0)
        if not button.underMouse():
            button._animate(button._hover_animation, 0.0)
        self._persist_order()

    def _persist_order(self) -> None:
        if self.config is None:
            return
        items = [
            dict(button.dock_item)
            for button in self._app_buttons
            if getattr(button, "dock_item", None)
        ]
        if items:
            self.config.save_dock_items(items)

    # ---- hover tooltip ----------------------------------------------------
    def _on_hover(self, button: QWidget | None) -> None:
        if button is None:
            self.tooltip.hide_soon()
            return
        self.tooltip.show_for(button.label_text, button)
        if self.tooltip.isVisible():
            place_after(int(self.tooltip.winId()), int(self.winId()))

    # ---- running indicator ------------------------------------------------
    @staticmethod
    def _window_rules(item: Dict[str, Any], path: str, args: list[str]) -> tuple[Any, ...]:
        shell_item = next(
            (
                str(arg)
                for arg in args
                if str(arg).lower().startswith("shell:appsfolder\\")
            ),
            "",
        )
        title_hint = str(item.get("window_title", "") or "").strip()
        if not title_hint and shell_item:
            # AUMID format is PackageFamilyName!ApplicationId.
            title_hint = shell_item.rsplit("!", 1)[-1]

        process_names = {
            name.lower()
            for name in (
                Path(path).name,
                Path(path).stem,
                *[
                    str(value)
                    for value in (item.get("window_process") or [])
                    if str(value)
                ],
                *[
                    Path(str(arg)).name
                    for arg in args
                    if str(arg).lower().endswith(".exe")
                ],
            )
            if name
        }
        if shell_item:
            # explorer.exe is only a launcher here; do not match random folders.
            process_names.discard("explorer")
            process_names.discard("explorer.exe")

        # Some apps show their main window from a helper process (Steam uses
        # steamwebhelper.exe). Treat executables installed under the same app
        # directory as the dock entry as belonging to it, but never for broad
        # system folders such as C:\Windows or Program Files itself.
        def norm_dir(value: str) -> str:
            return str(Path(os.path.expandvars(value))).casefold().rstrip("\\/")

        windows_dir = os.environ.get("WINDIR", r"C:\Windows")
        broad_dirs = {
            norm_dir(windows_dir),
            norm_dir(os.path.join(windows_dir, "System32")),
            norm_dir(os.environ.get("ProgramFiles", r"C:\Program Files")),
            norm_dir(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
            norm_dir(os.environ.get("LOCALAPPDATA", os.path.expanduser(r"~\AppData\Local"))),
            norm_dir(os.environ.get("APPDATA", os.path.expanduser(r"~\AppData\Roaming"))),
            norm_dir(os.path.expanduser("~")),
            norm_dir(Path(path).anchor) if path else "",
        }
        app_directory = norm_dir(str(Path(path).parent)) if path else ""
        app_root = "" if app_directory in broad_dirs else app_directory

        return (
            title_hint,
            process_names,
            bool(title_hint),
            Path(path).name.casefold() == "explorer.exe",
            bool(item.get("window_process")),
            app_root,
        )

    @staticmethod
    def _window_matches(
        rules: tuple[Any, ...],
        title: str,
        process_name: str,
        executable: str,
    ) -> bool:
        (
            title_hint,
            process_names,
            strict_title,
            is_explorer,
            explicit_process,
            app_root,
        ) = rules
        if not title:
            return False
        if is_explorer and title.casefold() == "program manager":
            return False

        names = {
            value
            for value in (
                (process_name or "").lower(),
                Path(executable).name.lower() if executable else "",
            )
            if value
        }
        executable_path = (executable or "").casefold().rstrip("\\/")
        same_app_dir = bool(
            app_root
            and executable_path
            and (
                executable_path == app_root
                or executable_path.startswith(app_root + os.sep)
            )
        )
        if strict_title:
            matched = title_hint.casefold() in title.casefold()
            if not matched and same_app_dir:
                matched = True
            elif not matched and process_names & names:
                matched = explicit_process
        else:
            matched = bool(process_names & names) or same_app_dir
        return matched

    @staticmethod
    def _window_snapshot() -> list[tuple[str, str, str]]:
        snapshot: list[tuple[str, str, str]] = []
        for hwnd in visible_windows():
            title = window_title(hwnd)
            if not title:
                continue
            pid = window_process_id(hwnd)
            process_name, executable = DockWidget._process_info(pid)
            snapshot.append((title, process_name, executable))
        return snapshot

    def _update_running_indicators(self) -> None:
        snapshot = self._window_snapshot()
        for button, rules in self._tracked_buttons:
            running = any(
                self._window_matches(rules, title, process_name, executable)
                for title, process_name, executable in snapshot
            )
            button.set_running(running)

    def _restyle(self) -> None:
        self.tooltip.apply_appearance()
        for index in range(self.buttons_layout.count()):
            widget = self.buttons_layout.itemAt(index).widget()
            if widget is not None:
                widget.update()

    # ---- editing ----------------------------------------------------------
    def _show_menu(self, button: DockAppButton, position: QPoint) -> None:
        item = next(
            (
                dict(current)
                for current in (self.config.dock_items if self.config else [])
                if str(current.get("id", "")) == button.item_id
            ),
            None,
        )
        if item is None:
            return
        menu = QMenu(self.card)
        menu.setStyleSheet(menu_qss())
        rename = menu.addAction("Переименовать")
        remove = menu.addAction("Удалить из панели")
        chosen = menu.exec(position)
        if chosen == rename:
            self._rename(item)
        elif chosen == remove:
            self._remove(item)

    def _rename(self, item: Dict[str, Any]) -> None:
        current_name = str(item.get("name", "") or "")
        name, accepted = QInputDialog.getText(
            self.card, "Переименовать", "Название приложения:", text=current_name
        )
        if not accepted or not name.strip():
            return
        items = self.config.dock_items
        for candidate in items:
            if candidate.get("id") == item.get("id"):
                candidate["name"] = name.strip()
                break
        self.config.save_dock_items(items)
        self.rebuild(self.config)

    def _remove(self, item: Dict[str, Any]) -> None:
        items = [
            candidate
            for candidate in self.config.dock_items
            if candidate.get("id") != item.get("id")
        ]
        self.config.save_dock_items(items)
        self.rebuild(self.config)
        self.notify("Удалено из панели", str(item.get("name", "")))

    def _add_app(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self.card,
            "Добавить приложение",
            os.path.expanduser("~"),
            "Программы (*.exe *.lnk *.bat *.cmd *.com *.msc *.appref-ms);;Все файлы (*.*)",
        )
        if not selected:
            return
        item = self._item_from_path(selected)
        items = self.config.dock_items
        items.append(item)
        self.config.save_dock_items(items)
        self.rebuild(self.config)
        self.notify("Приложение добавлено", str(item["name"]))

    @staticmethod
    def _item_from_path(path: str) -> Dict[str, Any]:
        source = os.path.abspath(os.path.expandvars(str(path)))
        item: Dict[str, Any] = {
            "id": f"app-{uuid.uuid4().hex[:8]}",
            "name": Path(source).stem or Path(source).name,
            "path": source,
            "args": [],
        }
        if source.casefold().endswith(".lnk"):
            target, args = resolve_shortcut(source)
            if target:
                item["path"] = target
                item["args"] = args
                item["shortcut"] = source
        return item

    def _item_path(self, item: Dict[str, Any]) -> tuple[str, list[str]]:
        path = os.path.expandvars(str(item.get("path", "") or "")).strip()
        args = [os.path.expandvars(str(arg)) for arg in (item.get("args") or [])]
        if not self._executable_exists(path):
            shortcut = os.path.expandvars(str(item.get("shortcut", "") or "")).strip()
            if shortcut and self._executable_exists(shortcut):
                path, args = shortcut, []
        if path:
            resolved = shutil.which(path)
            if resolved:
                path = os.path.expandvars(resolved)
        return path, args

    @staticmethod
    def _custom_icon(item: Dict[str, Any]) -> QIcon | None:
        """Load ``"icon"`` from the dock item, relative to the data folder.

        Lets a square full-bleed logo be replaced with a round, transparent
        or otherwise dock-friendly asset without touching the app itself.
        """

        raw = str(item.get("icon", "") or "").strip()
        if not raw:
            return None
        candidate = data_file(raw)
        if not candidate.is_file():
            return None
        icon = QIcon(str(candidate))
        return None if icon.isNull() else icon

    # ---- launch / focus ---------------------------------------------------
    def _activate(self, item: Dict[str, Any]) -> None:
        path, args = self._item_path(item)
        lowered = path.casefold()
        if lowered.endswith(".lnk") or lowered.endswith(".appref-ms"):
            try:
                os.startfile(path)  # type: ignore[attr-defined]
            except OSError as exc:
                self.notify("Не удалось запустить", str(exc))
            return
        if not path or not self._executable_exists(path):
            self.notify(
                "Не удалось запустить",
                f"Путь для «{item.get('name', 'приложение')}» не найден",
            )
            return

        if self._focus_existing(item, path, args):
            return

        try:
            subprocess.Popen(
                [path, *args],
                creationflags=subprocess.DETACHED_PROCESS
                | subprocess.CREATE_NEW_PROCESS_GROUP,
                close_fds=True,
            )
        except OSError as exc:
            self.notify("Не удалось запустить", str(exc))

    def _focus_existing(
        self, item: Dict[str, Any], path: str, args: list[str]
    ) -> bool:
        rules = self._window_rules(item, path, args)
        for hwnd in visible_windows():
            title = window_title(hwnd)
            if not title:
                continue
            pid = window_process_id(hwnd)
            process_name, executable = self._process_info(pid)
            if self._window_matches(
                rules, title, process_name, executable
            ) and restore_and_focus(hwnd):
                return True
        return False

    @staticmethod
    def _process_info(pid: int) -> tuple[str, str]:
        if not pid:
            return "", ""
        try:
            process = psutil.Process(pid)
            name = process.name()
            try:
                executable = process.exe()
            except (psutil.AccessDenied, psutil.NoSuchProcess):
                executable = ""
            return name, executable
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            return "", ""

    @staticmethod
    def _executable_exists(path: str) -> bool:
        if not path:
            return False
        return bool(shutil.which(path) or Path(path).exists())


class NotesWidget(CardWindow):
    def __init__(self, *args, notes_path: Path, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.notes_path = notes_path
        self.content.setSpacing(8)

        self.header = QLabel("ЗАМЕТКИ")
        self.header.setObjectName("muted")
        self.header.setStyleSheet(
            f"QLabel#muted {{ color: {palette().muted_dim}; font-size: 10px; }}"
        )
        header_font = QFont(self.font_family, 10, QFont.Weight.DemiBold)
        header_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.3)
        self.header.setFont(header_font)

        self._return_timer = QTimer(self)
        self._return_timer.setSingleShot(True)
        self._return_timer.timeout.connect(self.return_to_desktop_layer)

        self.editor = QTextEdit(self.card)
        self.editor.setPlaceholderText("Быстрые заметки…")
        self.editor.setStyleSheet(notes_editor_qss())
        self.content.addWidget(self.header)
        self.content.addWidget(self.editor)
        self.editor.installEventFilter(self)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self.save)
        self.editor.textChanged.connect(self._schedule_save)
        self.load()

    def _restyle(self) -> None:
        self.header.setStyleSheet(
            f"QLabel#muted {{ color: {palette().muted_dim}; font-size: 10px; }}"
        )
        self.editor.setStyleSheet(notes_editor_qss())

    def _activate_on_click(self) -> bool:
        # Notes need real keyboard focus for typing.
        return False

    def event(self, event) -> bool:  # noqa: N802
        # Native activation changes are more reliable than focusOutEvent here:
        # WS_EX_NOACTIVATE is restored while the window is still active.
        if event.type() == QEvent.Type.WindowActivate:
            self._return_timer.stop()
        elif event.type() == QEvent.Type.WindowDeactivate:
            self._return_timer.start(80)
        return super().event(event)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self.editor and event.type() == QEvent.Type.MouseButtonPress:
            # Only this explicit interaction is allowed to take focus.
            self._return_timer.stop()
            hwnd = int(self.winId())
            prevent_activation(hwnd, False)
            focus_window(hwnd)
            self.editor.setFocus()
        return super().eventFilter(obj, event)

    def focusOutEvent(self, event) -> None:  # noqa: N802
        super().focusOutEvent(event)
        # Let Windows finish moving foreground before re-pinning to the desktop.
        self._return_timer.start(80)

    def set_path(self, path: Path) -> None:
        self.save()
        self.notes_path = path
        self.load()

    def load(self) -> None:
        try:
            text = self.notes_path.read_text(encoding="utf-8") if self.notes_path.exists() else ""
        except OSError:
            text = ""
        self.editor.blockSignals(True)
        self.editor.setPlainText(text)
        self.editor.blockSignals(False)

    def _schedule_save(self) -> None:
        self._save_timer.start(700)

    def save(self) -> None:
        try:
            self.notes_path.write_text(self.editor.toPlainText(), encoding="utf-8")
        except OSError:
            pass
