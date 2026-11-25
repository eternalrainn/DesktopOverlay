"""Glassmorphism / monochrome desktop overlay for Windows.

Run with:  python main.py
"""

from __future__ import annotations

import logging
import sys
import threading
from logging.handlers import RotatingFileHandler

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QFont, QIcon
from PyQt6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon

from overlay.autostart import is_enabled as autostart_is_enabled
from overlay.autostart import set_enabled as autostart_set_enabled
from overlay.config import APP_VERSION, Config, app_dir, data_file
from overlay.hotkeys import HotkeyManager
from overlay.layout import Layout
from overlay.media import MediaController
from overlay.single_instance import acquire as acquire_single_instance
from overlay.single_instance import show_already_running
from overlay.theme import (
    DEFAULT_ACCENT,
    DEFAULT_OPACITY,
    DEFAULT_THEME,
    normalize_appearance,
    set_palette,
)
from overlay.tray import TrayIcon
from overlay.volume import PlayerVolume
from overlay.widgets import (
    ClockWidget,
    DockWidget,
    MediaWidget,
    NotesWidget,
    RootWindow,
    SystemWidget,
)
from overlay.win_desktop import (
    owner_of,
    place_after,
    prepare_overlay_window,
    send_to_bottom,
    set_owner,
    wallpaper_workerw,
)

LOG_PATH = app_dir() / "overlay.log"
LOG_MAX_BYTES = 512 * 1024
LOG_BACKUPS = 2

HOTKEY_LABELS = {
    "toggle_overlay": "Скрыть/показать оверлей",
    "toggle_lock": "Блокировка перемещения",
    "reset_layout": "Сбросить расположение",
    "media_toggle": "Медиа: пауза/воспроизведение",
    "media_next": "Медиа: следующий трек",
    "media_previous": "Медиа: предыдущий трек",
}


def main() -> int:
    if not acquire_single_instance():
        logging.info("Desktop Overlay уже запущен, второй экземпляр не нужен")
        show_already_running()
        return 0

    handlers = None
    try:
        handlers = [
            RotatingFileHandler(
                LOG_PATH,
                maxBytes=LOG_MAX_BYTES,
                backupCount=LOG_BACKUPS,
                encoding="utf-8",
            )
        ]
    except OSError:
        # A locked log must not prevent the overlay from starting.
        pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=handlers,
    )
    logging.info("Запуск Desktop Overlay %s", APP_VERSION)

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app_icon_path = data_file("assets/DesktopOverlay.ico")
    if app_icon_path.is_file():
        app.setWindowIcon(QIcon(str(app_icon_path)))

    config = Config()
    app.setFont(QFont(config.font_family, 10))

    def current_appearance() -> tuple[str, float, str]:
        state = config.appearance
        return normalize_appearance(
            str(state.get("theme", DEFAULT_THEME)),
            state.get("opacity", DEFAULT_OPACITY),
            state.get("accent", DEFAULT_ACCENT),
        )

    def save_widget_opacity(key: str, value: float | None) -> None:
        """Persist a per-card opacity, or clear it back to the global level."""

        config.set_opacity_override(key, value)
        if value is None:
            logging.info("Прозрачность %s: как у остальных карточек", key)
        else:
            level = config.opacity_overrides.get(key, value)
            logging.info("Прозрачность %s: %.0f%%", key, float(level) * 100)

    # Widget constructors read palette(), so define it before RootWindow and
    # before any card is created. Existing configs without the block keep the
    # previous dark look at 80% opacity.
    initial_theme, initial_opacity, initial_accent = current_appearance()
    set_palette(initial_theme, initial_opacity, initial_accent)

    screen = app.primaryScreen()
    layout = Layout(app_dir() / "layout.json", screen)

    def report_settings_warnings() -> None:
        messages = [
            message
            for message in (config.warning, layout.warning)
            if message
        ]
        if messages:
            notify("Настройки восстановлены", "\n".join(messages))

    root = RootWindow(screen)
    widgets: dict = {}
    tray: TrayIcon | None = None
    overlay_hidden = False

    def notify(title: str, body: str) -> None:
        if tray is not None:
            tray.notify(title, body)

    def apply_lock() -> None:
        for widget in widgets.values():
            widget.set_locked(layout.locked)
        if tray is not None:
            tray.set_locked(layout.locked)

    def toggle_lock(checked: bool) -> None:
        layout.set_locked(bool(checked))
        apply_lock()

    def apply_autostart(enabled: bool) -> None:
        try:
            autostart_set_enabled(bool(enabled))
        except OSError as exc:
            logging.warning("Не удалось обновить автозапуск: %s", exc)
        active = autostart_is_enabled()
        if tray is not None:
            tray.set_autostart(active)
        logging.info("Автозапуск: %s", "включён" if active else "выключен")

    def toggle_autostart(enabled: bool) -> None:
        config.data["autostart"] = bool(enabled)
        config.save()
        apply_autostart(bool(enabled))
        notify("Автозапуск", "Включён" if enabled else "Выключен")

    def apply_appearance() -> None:
        theme, opacity, accent = current_appearance()
        set_palette(theme, opacity, accent)
        overrides = config.opacity_overrides
        for key, widget in widgets.items():
            widget.set_opacity_override(overrides.get(key))
            widget.apply_appearance()
        if tray is not None:
            tray.set_appearance(theme, opacity, accent)

    def save_appearance(
        theme: str | None = None,
        opacity: float | None = None,
        accent: str | None = None,
    ) -> None:
        current_theme, current_opacity, current_accent = current_appearance()
        theme_value, opacity_value, accent_value = normalize_appearance(
            theme if theme is not None else current_theme,
            opacity if opacity is not None else current_opacity,
            accent if accent is not None else current_accent,
        )
        config.set_appearance(theme_value, opacity_value, accent_value)
        apply_appearance()
        logging.info(
            "Оформление: тема=%s, прозрачность=%.0f%%, акцент=%s",
            theme_value,
            opacity_value * 100,
            accent_value,
        )

    def set_widget_visible(key: str, visible: bool) -> None:
        nonlocal overlay_hidden
        config.set_widget_visible(key, visible)
        widget = widgets.get(key)
        if widget is not None:
            widget.setVisible(bool(visible))
        if tray is not None:
            tray.set_widget_visible(key, bool(visible))
        if visible:
            # The tray action brought part of the overlay back; the next
            # hotkey press should hide it again instead of "showing" it.
            overlay_hidden = False
            # A re-shown Tool window may lose its place in the desktop z-order.
            QTimer.singleShot(0, pin_all)

    def reload_config() -> None:
        nonlocal overlay_hidden
        config.load()
        apply_autostart(bool(config.get("autostart", True)))
        app.setFont(QFont(config.font_family, 10))
        apply_appearance()
        system.set_warning_gb(config.disk_warning_gb)
        system.set_interval(config.system_interval_ms)
        media.set_interval(config.media_interval_ms)
        dock.rebuild(config)
        notes.set_path(app_dir() / str(config.get("notes_file", "notes.txt")))
        visible = config.visible_widgets
        overlay_hidden = False
        for key, widget in widgets.items():
            shown = visible.get(key, True)
            widget.setVisible(shown)
            if tray is not None:
                tray.set_widget_visible(key, shown)
        layout.load()
        apply_layout_geometry()
        apply_lock()
        pin_all()
        setup_hotkeys()
        report_settings_warnings()
        notify("Конфиг перезагружен", "config.json и layout.json применены")

    def quit_app() -> None:
        logging.info("Выход по запросу пользователя")
        notes.save()
        media.stop()
        volume.close()
        app.quit()

    autostart_wanted = bool(config.get("autostart", True))
    if QSystemTrayIcon.isSystemTrayAvailable():
        tray = TrayIcon(
            toggle_lock,
            reload_config,
            quit_app,
            toggle_autostart,
            autostart_wanted,
            visible_state=config.visible_widgets,
            visibility_callback=set_widget_visible,
            reset_callback=lambda: reset_layout(),
            appearance=config.appearance,
            theme_callback=lambda value: save_appearance(theme=value),
            opacity_callback=lambda value: save_appearance(opacity=value),
            accent_callback=lambda value: save_appearance(accent=value),
            version=APP_VERSION,
        )
    else:
        logging.warning("Системный трей недоступен")
    apply_autostart(autostart_wanted)
    report_settings_warnings()

    def save_position(key: str, x: int, y: int) -> None:
        logging.info("MOVE %s -> %s,%s", key, x, y)
        layout.set_position(key, x, y)

    def save_geometry(key: str, x: int, y: int, w: int, h: int) -> None:
        logging.info("RESIZE %s -> %s,%s %sx%s", key, x, y, w, h)
        layout.set_geometry(key, x, y, w, h)

    widget_args = dict(on_moved=save_position, font_family=config.font_family)
    widgets["clock"] = ClockWidget("clock", layout.get("clock"), **widget_args)
    widgets["system"] = SystemWidget(
        "system",
        layout.get("system"),
        warning_gb=config.disk_warning_gb,
        interval_ms=config.system_interval_ms,
        **widget_args,
    )
    widgets["media"] = MediaWidget("media", layout.get("media"), **widget_args)
    widgets["dock"] = DockWidget(
        "dock",
        layout.get("dock"),
        config=config,
        notify=notify,
        on_resized=save_geometry,
        **widget_args,
    )
    widgets["notes"] = NotesWidget(
        "notes",
        layout.get("notes"),
        notes_path=app_dir() / str(config.get("notes_file", "notes.txt")),
        **widget_args,
    )
    system: SystemWidget = widgets["system"]
    dock: DockWidget = widgets["dock"]
    notes: NotesWidget = widgets["notes"]
    media_widget: MediaWidget = widgets["media"]
    for widget in widgets.values():
        widget.on_opacity_changed = save_widget_opacity
    apply_appearance()

    media = MediaController(config.media_interval_ms)
    media.trackChanged.connect(media_widget.set_track)
    media.artChanged.connect(media_widget.set_art)
    media.timelineChanged.connect(media_widget.set_timeline)
    media.playbackChanged.connect(
        lambda playing: media_widget.set_playing(bool(playing))
    )
    media.statusChanged.connect(lambda text: logging.info("Медиа: %s", text))
    media.sourceChanged.connect(media_widget.set_source)
    media_widget.seekRequested.connect(media.seek)

    media_widget.prev_button.clicked.connect(media.previous)
    media_widget.play_button.clicked.connect(media.toggle)
    media_widget.next_button.clicked.connect(media.next)

    # Start only after every media signal is connected, otherwise the first
    # track (or the "no session" state) is emitted before anyone is listening.
    media.start()

    # Per-player volume: match the SMTC source to its WASAPI audio session.
    volume = PlayerVolume()
    media_widget.volumeRequested.connect(volume.set_volume)

    def poll_volume() -> None:
        media_widget.set_volume(volume.current(media_widget.current_source))

    # WASAPI pushes session volume changes; coalesce them into one poll so the
    # icon follows the player without waiting for the safety timer below.
    volume.refresh.connect(poll_volume)

    volume_timer = QTimer()
    volume_timer.timeout.connect(poll_volume)
    volume_timer.start(250)

    root.show()
    visible = config.visible_widgets
    for key, widget in widgets.items():
        if visible.get(key, True):
            widget.show()
    apply_lock()

    # Native handles exist now. Bind to WorkerW and enforce the desktop layer.
    def pin_all() -> None:
        desktop_hwnd = wallpaper_workerw()
        if not desktop_hwnd:
            logging.warning("Не найден WorkerW; оверлей останется обычным окном")
            return

        root_hwnd = int(root.winId())
        if owner_of(root_hwnd) != desktop_hwnd:
            set_owner(root_hwnd, desktop_hwnd)
        prepare_overlay_window(root_hwnd)

        for widget in widgets.values():
            hwnd = int(widget.winId())
            if owner_of(hwnd) != desktop_hwnd:
                set_owner(hwnd, desktop_hwnd)
            prepare_overlay_window(hwnd)

        # HWND_BOTTOM pins the whole group to the desktop layer; the explicit
        # insert-after chain then guarantees the exact order inside the group.
        for key in ("notes", "dock", "media", "system", "clock"):
            send_to_bottom(int(widgets[key].winId()))
        send_to_bottom(root_hwnd)

        # SetWindowPos with a window handle places that window *below* it.
        # Walk from the top card down to the root to get:
        # notes > dock > media > system > clock > root.
        previous = int(widgets["notes"].winId())
        for key in ("dock", "media", "system", "clock"):
            hwnd = int(widgets[key].winId())
            place_after(hwnd, previous)
            previous = hwnd
        place_after(root_hwnd, previous)
        logging.info("Оверлей закреплён на слое рабочего стола (%s)", desktop_hwnd)

    def apply_layout_geometry() -> None:
        """Move every card to the coordinates stored in layout.json."""

        current = app.primaryScreen()
        layout.screen = current
        root.setGeometry(current.geometry())
        for key, widget in widgets.items():
            item = layout.get(key)
            if not item:
                continue
            if key == "dock":
                # Dock size follows its icons; restore its centre and refit so
                # an old width in layout.json cannot push it sideways.
                dock.restore_layout(item)
            else:
                widget.setGeometry(item["x"], item["y"], item["w"], item["h"])

    def reset_layout() -> None:
        answer = QMessageBox.question(
            None,
            "Сбросить расположение",
            "Вернуть все виджеты на стандартные места?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        layout.reset(app.primaryScreen())
        apply_layout_geometry()
        pin_all()
        notify("Раскладка сброшена", "Виджеты возвращены на стандартные места")

    reflow_timer = QTimer()
    reflow_timer.setSingleShot(True)
    reflow_timer.setInterval(250)

    def reflow_layout() -> None:
        layout.reflow(app.primaryScreen())
        apply_layout_geometry()
        pin_all()

    reflow_timer.timeout.connect(reflow_layout)

    def schedule_reflow(*_args) -> None:
        reflow_timer.start()

    def watch_screen(qscreen) -> None:
        qscreen.availableGeometryChanged.connect(schedule_reflow)
        qscreen.geometryChanged.connect(schedule_reflow)
        qscreen.logicalDotsPerInchChanged.connect(schedule_reflow)

    for qscreen in app.screens():
        watch_screen(qscreen)
    app.screenAdded.connect(watch_screen)
    app.screenRemoved.connect(schedule_reflow)
    app.primaryScreenChanged.connect(schedule_reflow)

    notes.on_return_to_desktop = pin_all

    def toggle_overlay_visibility() -> None:
        nonlocal overlay_hidden
        overlay_hidden = not overlay_hidden
        if overlay_hidden:
            for widget in widgets.values():
                widget.hide()
            logging.info("Оверлей скрыт горячей клавишей")
            return
        visible = config.visible_widgets
        for key, widget in widgets.items():
            widget.setVisible(visible.get(key, True))
        QTimer.singleShot(0, pin_all)
        logging.info("Оверлей показан горячей клавишей")

    def media_hotkey(action: str) -> None:
        logging.info("Медиа-хоткей: %s", action)
        if action == "toggle":
            media.toggle()
        elif action == "next":
            media.next()
        elif action == "previous":
            media.previous()

    hotkey_actions = {
        "toggle_overlay": toggle_overlay_visibility,
        "toggle_lock": lambda: toggle_lock(not layout.locked),
        "reset_layout": reset_layout,
        "media_toggle": lambda: media_hotkey("toggle"),
        "media_next": lambda: media_hotkey("next"),
        "media_previous": lambda: media_hotkey("previous"),
    }

    def dispatch_hotkey(action: str) -> None:
        handler = hotkey_actions.get(action)
        if handler is None:
            return
        # Leave the native message handler before opening dialogs or moving
        # windows; a modal reset prompt must not run inside the filter.
        QTimer.singleShot(0, handler)

    hotkey_manager = HotkeyManager(dispatch_hotkey)

    def setup_hotkeys() -> None:
        hotkey_manager.unregister_all()
        hints: dict[str, str] = {}
        failures: list[str] = []
        for action, sequence in config.hotkeys.items():
            label = HOTKEY_LABELS.get(action)
            if label is None:
                logging.warning("Неизвестное действие хоткея: %s", action)
                continue
            ok, error = hotkey_manager.register(action, sequence)
            if ok:
                hints[sequence] = label
            else:
                failures.append(f"{sequence} — {label}: {error}")
        if tray is not None:
            tray.set_hotkeys(hints)
        for failure in failures:
            logging.warning("Хоткей не зарегистрирован: %s", failure)
        if failures and tray is not None:
            tray.notify(
                "Горячие клавиши",
                "Не удалось зарегистрировать:\n" + "\n".join(failures),
            )

    app.installNativeEventFilter(hotkey_manager)
    setup_hotkeys()
    app.aboutToQuit.connect(hotkey_manager.close)

    QTimer.singleShot(0, pin_all)

    def handle_exception(exc_type, exc_value, exc_tb) -> None:
        logging.critical(
            "Необработанное исключение", exc_info=(exc_type, exc_value, exc_tb)
        )
        if tray is not None:
            tray.notify(
                "Ошибка Desktop Overlay", f"{exc_type.__name__}: {exc_value}"
            )

    sys.excepthook = handle_exception

    def handle_thread_exception(args) -> None:
        handle_exception(args.exc_type, args.exc_value, args.exc_traceback)

    threading.excepthook = handle_thread_exception

    app.aboutToQuit.connect(media.stop)
    app.aboutToQuit.connect(notes.save)
    app.aboutToQuit.connect(volume.close)
    logging.info("Оверлей запущен")
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
