"""System tray icon and menu."""

from __future__ import annotations

from typing import Callable

from PyQt6.QtCore import PYQT_VERSION_STR, QT_VERSION_STR
from PyQt6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QIcon,
    QPainter,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import QMenu, QMessageBox, QSystemTrayIcon

from .theme import (
    ACCENT_PRESETS,
    DEFAULT_ACCENT,
    DEFAULT_OPACITY,
    DEFAULT_THEME,
    OPACITY_LEVELS,
    THEME_LABELS,
    THEME_ORDER,
)


WIDGET_LABELS = (
    ("clock", "Часы"),
    ("system", "Метрики"),
    ("notes", "Заметки"),
    ("media", "Медиа"),
    ("dock", "Док"),
)


def make_icon() -> QIcon:
    pixmap = QPixmap(64, 64)
    pixmap.fill(QColor(0, 0, 0, 0))

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(24, 24, 29, 245))
    painter.setPen(QPen(QColor(255, 255, 255, 55), 1))
    painter.drawRoundedRect(5, 5, 54, 54, 13, 13)

    painter.setPen(QPen(QColor(240, 240, 245), 3))
    painter.setBrush(QColor(0, 0, 0, 0))
    painter.drawEllipse(18, 18, 28, 28)
    painter.drawLine(32, 32, 32, 24)
    painter.drawLine(32, 32, 38, 35)
    painter.end()
    return QIcon(pixmap)


class TrayIcon(QSystemTrayIcon):
    def __init__(
        self,
        lock_callback: Callable[[bool], None],
        reload_callback: Callable[[], None],
        quit_callback: Callable[[], None],
        autostart_callback: Callable[[bool], None] | None = None,
        autostart_enabled: bool = False,
        visible_state: dict | None = None,
        visibility_callback: Callable[[str, bool], None] | None = None,
        reset_callback: Callable[[], None] | None = None,
        appearance: dict | None = None,
        theme_callback: Callable[[str], None] | None = None,
        opacity_callback: Callable[[float], None] | None = None,
        accent_callback: Callable[[str], None] | None = None,
        version: str = "",
    ) -> None:
        super().__init__(make_icon())
        self._version = version
        tooltip = "Desktop Overlay"
        if version:
            tooltip = f"Desktop Overlay {version}"
        self.setToolTip(tooltip)

        self._widget_actions: dict[str, QAction] = {}
        self._theme_actions: dict[str, QAction] = {}
        self._opacity_actions: dict[float, QAction] = {}
        self._accent_actions: dict[str, QAction] = {}
        state = appearance if isinstance(appearance, dict) else {}
        current_theme = str(state.get("theme", DEFAULT_THEME))
        try:
            current_opacity = float(state.get("opacity", DEFAULT_OPACITY))
        except (TypeError, ValueError):
            current_opacity = DEFAULT_OPACITY
        current_accent = str(state.get("accent", DEFAULT_ACCENT))

        menu = QMenu()
        self.lock_action = menu.addAction("Заблокировать перемещение виджетов")
        self.lock_action.setCheckable(True)
        self.lock_action.triggered.connect(lock_callback)
        self.autostart_action = menu.addAction("Автозапуск при входе в Windows")
        self.autostart_action.setCheckable(True)
        self.autostart_action.setChecked(bool(autostart_enabled))
        if autostart_callback is not None:
            self.autostart_action.triggered.connect(autostart_callback)
        else:
            self.autostart_action.setEnabled(False)

        menu.addSeparator()
        widgets_menu = menu.addMenu("Виджеты")
        for key, label in WIDGET_LABELS:
            action = widgets_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(bool((visible_state or {}).get(key, True)))
            if visibility_callback is not None:
                action.triggered.connect(
                    lambda checked, current=key: visibility_callback(current, checked)
                )
            else:
                action.setEnabled(False)
            self._widget_actions[key] = action

        appearance_menu = menu.addMenu("Оформление")
        theme_menu = appearance_menu.addMenu("Тема")
        theme_group = QActionGroup(self)
        theme_group.setExclusive(True)
        for key in THEME_ORDER:
            action = theme_menu.addAction(THEME_LABELS[key])
            action.setCheckable(True)
            action.setChecked(key == current_theme)
            if theme_callback is not None:
                action.triggered.connect(
                    lambda checked, value=key: theme_callback(value)
                )
            else:
                action.setEnabled(False)
            theme_group.addAction(action)
            self._theme_actions[key] = action

        opacity_menu = appearance_menu.addMenu("Прозрачность")
        opacity_group = QActionGroup(self)
        opacity_group.setExclusive(True)
        for level in OPACITY_LEVELS:
            action = opacity_menu.addAction(f"{int(round(level * 100))}%")
            action.setCheckable(True)
            action.setChecked(abs(level - current_opacity) < 0.01)
            if opacity_callback is not None:
                action.triggered.connect(
                    lambda checked, value=level: opacity_callback(value)
                )
            else:
                action.setEnabled(False)
            opacity_group.addAction(action)
            self._opacity_actions[level] = action

        accent_menu = appearance_menu.addMenu("Акцент")
        accent_group = QActionGroup(self)
        accent_group.setExclusive(True)
        for label, value in ACCENT_PRESETS:
            action = accent_menu.addAction(self._color_icon(value), label)
            action.setCheckable(True)
            action.setChecked(value.casefold() == current_accent.casefold())
            if accent_callback is not None:
                action.triggered.connect(
                    lambda checked, color=value: accent_callback(color)
                )
            else:
                action.setEnabled(False)
            accent_group.addAction(action)
            self._accent_actions[value] = action

        reset_action = menu.addAction("Сбросить расположение")
        if reset_callback is not None:
            reset_action.triggered.connect(lambda: reset_callback())
        else:
            reset_action.setEnabled(False)

        self._hotkeys_menu = menu.addMenu("Горячие клавиши")
        self.set_hotkeys({})

        menu.addSeparator()
        reload_action = menu.addAction("Перезагрузить конфиг")
        reload_action.triggered.connect(lambda: reload_callback())
        menu.addSeparator()
        about_action = menu.addAction("О программе")
        about_action.triggered.connect(self._show_about)
        quit_action = menu.addAction("Выход")
        quit_action.triggered.connect(lambda: quit_callback())
        self.setContextMenu(menu)
        self.show()

    @staticmethod
    def _color_icon(value: str) -> QIcon:
        pixmap = QPixmap(14, 14)
        pixmap.fill(QColor(0, 0, 0, 0))
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor(255, 255, 255, 90), 1))
        painter.setBrush(QColor(value))
        painter.drawEllipse(1, 1, 12, 12)
        painter.end()
        return QIcon(pixmap)

    def _show_about(self) -> None:
        lines = ["Desktop Overlay" + (f" {self._version}" if self._version else "")]
        lines.append("")
        lines.append("Часы, метрики, медиа, заметки и док на слое рабочего стола.")
        lines.append(f"Qt {QT_VERSION_STR} · PyQt {PYQT_VERSION_STR}")
        QMessageBox.about(None, "О программе", "\n".join(lines))

    def set_locked(self, value: bool) -> None:
        self.lock_action.setChecked(bool(value))

    def set_autostart(self, value: bool) -> None:
        self.autostart_action.setChecked(bool(value))

    def set_widget_visible(self, key: str, value: bool) -> None:
        action = self._widget_actions.get(key)
        if action is not None:
            action.setChecked(bool(value))

    def set_appearance(self, theme: str, opacity: float, accent: str) -> None:
        action = self._theme_actions.get(str(theme))
        if action is not None:
            action.setChecked(True)
        try:
            value = float(opacity)
        except (TypeError, ValueError):
            value = DEFAULT_OPACITY
        for level, action in self._opacity_actions.items():
            action.setChecked(abs(level - value) < 0.01)
        target = str(accent).casefold()
        for preset, action in self._accent_actions.items():
            action.setChecked(preset.casefold() == target)

    def set_hotkeys(self, hints: dict[str, str]) -> None:
        """Show the active hotkeys as informational, disabled menu entries."""

        self._hotkeys_menu.clear()
        if not hints:
            empty = self._hotkeys_menu.addAction("Не настроены")
            empty.setEnabled(False)
            return
        for sequence, label in hints.items():
            action = self._hotkeys_menu.addAction(f"{sequence} — {label}")
            action.setEnabled(False)

    def notify(self, title: str, body: str) -> None:
        self.showMessage(title, body, QSystemTrayIcon.MessageIcon.Information, 2600)
