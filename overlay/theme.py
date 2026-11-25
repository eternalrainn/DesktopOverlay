"""Color themes, card opacity and accent colors for the overlay."""

from __future__ import annotations

from dataclasses import dataclass

from PyQt6.QtGui import QColor

DEFAULT_THEME = "dark"
DEFAULT_OPACITY = 0.8
DEFAULT_ACCENT = "#8AB4F8"

MIN_OPACITY = 0.45
MAX_OPACITY = 1.0

THEME_LABELS = {
    "dark": "Тёмная",
    "light": "Светлая",
}
THEME_ORDER = ("dark", "light")

OPACITY_LEVELS = (0.5, 0.6, 0.7, 0.8, 0.9, 1.0)

ACCENT_PRESETS = (
    ("Голубой", "#8AB4F8"),
    ("Мятный", "#8FE3C0"),
    ("Лавандовый", "#C3A6FF"),
    ("Янтарный", "#FFC77D"),
    ("Монохром", "#E6E7EE"),
    ("Серый", "#7D838C"),
    ("Тёмно-серый", "#474C55"),
    ("Чёрный", "#000000"),
)


@dataclass(frozen=True)
class Palette:
    name: str
    opacity: float
    accent: str
    text: str
    text_soft: str
    muted: str
    muted_dim: str
    warn: str
    card_top: tuple[int, int, int]
    card_bottom: tuple[int, int, int]
    on_card: tuple[int, int, int]
    border: tuple[int, int, int]
    border_alpha: int

    @property
    def alpha(self) -> int:
        return int(round(255 * self.opacity))

    @property
    def is_light(self) -> bool:
        return self.name == "light"

    @property
    def menu_background(self) -> tuple[int, int, int]:
        return (250, 250, 253) if self.is_light else (24, 24, 31)


def rgba(color: tuple[int, int, int], alpha: int) -> str:
    red, green, blue = color
    alpha = max(0, min(255, int(alpha)))
    return f"rgba({red}, {green}, {blue}, {alpha})"


def accent_color(value: str | None = None) -> QColor:
    source = value if value else palette().accent
    color = QColor(source)
    if not color.isValid():
        color = QColor(DEFAULT_ACCENT)
    return color


def accent_rgba(alpha: int) -> str:
    color = accent_color()
    return rgba((color.red(), color.green(), color.blue()), alpha)


def clamp_opacity(value: float | int | str) -> float | None:
    """Return a usable 0.45..1.0 opacity, or None for unparsable input."""

    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return min(MAX_OPACITY, max(MIN_OPACITY, number))


def normalize_appearance(
    theme: str = DEFAULT_THEME,
    opacity: float = DEFAULT_OPACITY,
    accent: str = DEFAULT_ACCENT,
) -> tuple[str, float, str]:
    """Clamp saved appearance values to values the UI can actually show."""

    name = theme if theme in THEME_LABELS else DEFAULT_THEME
    try:
        value = float(opacity)
    except (TypeError, ValueError):
        value = DEFAULT_OPACITY
    value = min(MAX_OPACITY, max(MIN_OPACITY, value))
    color = QColor(str(accent or ""))
    accent_value = str(accent) if color.isValid() else DEFAULT_ACCENT
    return name, value, accent_value


def build_palette(
    theme: str = DEFAULT_THEME,
    opacity: float = DEFAULT_OPACITY,
    accent: str = DEFAULT_ACCENT,
) -> Palette:
    name, value, accent_value = normalize_appearance(theme, opacity, accent)

    if name == "light":
        return Palette(
            name=name,
            opacity=value,
            accent=accent_value,
            text="#1B1B21",
            text_soft="#2E2E37",
            muted="rgba(52, 54, 64, 168)",
            muted_dim="rgba(60, 62, 72, 122)",
            warn="rgba(196, 66, 38, 225)",
            card_top=(249, 249, 252),
            card_bottom=(227, 228, 236),
            on_card=(24, 24, 30),
            border=(0, 0, 0),
            border_alpha=24,
        )

    return Palette(
        name="dark",
        opacity=value,
        accent=accent_value,
        text="#F2F2F5",
        text_soft="#DCDDE6",
        muted="rgba(208, 210, 220, 172)",
        muted_dim="rgba(190, 192, 204, 135)",
        warn="rgba(255, 158, 128, 225)",
        card_top=(38, 39, 46),
        card_bottom=(16, 16, 21),
        on_card=(255, 255, 255),
        border=(255, 255, 255),
        border_alpha=30,
    )


_CURRENT = build_palette()


def palette() -> Palette:
    return _CURRENT


def set_palette(
    theme: str = DEFAULT_THEME,
    opacity: float = DEFAULT_OPACITY,
    accent: str = DEFAULT_ACCENT,
) -> Palette:
    global _CURRENT
    _CURRENT = build_palette(theme, opacity, accent)
    return _CURRENT


# ---- stylesheet builders -------------------------------------------------


def card_background_qss(alpha: int | None = None) -> str:
    current = palette()
    value = current.alpha if alpha is None else max(0, min(255, int(alpha)))
    bottom = min(255, value + (8 if current.is_light else 10))
    return f"""
    QFrame#cardBackground {{
        background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
            stop:0 {rgba(current.card_top, value)},
            stop:1 {rgba(current.card_bottom, bottom)});
        border: none;
        border-radius: 14px;
    }}
    """


def card_border_qss(border: int | None = None) -> str:
    current = palette()
    value = current.border_alpha if border is None else max(0, min(255, int(border)))
    return f"""
    QFrame#card {{
        background: transparent;
        border: 1px solid {rgba(current.border, value)};
        border-radius: 14px;
    }}
    """


def menu_qss() -> str:
    current = palette()
    return f"""
    QMenu {{
        background: {rgba(current.menu_background, 246)};
        border: 1px solid {rgba(current.on_card, 28)};
        border-radius: 10px;
        padding: 5px;
        color: {current.text};
        font-size: 11px;
    }}
    QMenu::item {{
        padding: 6px 16px;
        border-radius: 6px;
    }}
    QMenu::item:selected {{
        background: {rgba(current.on_card, 26)};
    }}
    QMenu::separator {{
        height: 1px;
        margin: 3px 8px;
        background: {rgba(current.on_card, 20)};
    }}
    """


def slider_qss() -> str:
    current = palette()
    groove = rgba(current.on_card, 26)
    filled = accent_rgba(220)
    handle_border = rgba(current.on_card, 70)
    return f"""
    QSlider::groove:horizontal {{
        height: 5px;
        border-radius: 3px;
        background: {groove};
    }}
    QSlider::sub-page:horizontal {{
        height: 5px;
        border-radius: 3px;
        background: {filled};
    }}
    QSlider::add-page:horizontal {{
        height: 5px;
        border-radius: 3px;
        background: {groove};
    }}
    QSlider::handle:horizontal {{
        width: 12px;
        height: 12px;
        margin: -4px 0;
        border-radius: 6px;
        background: #FFFFFF;
        border: 1px solid {handle_border};
    }}
    """


def art_qss() -> str:
    current = palette()
    return f"""
    QLabel#art {{
        color: {rgba(current.on_card, 145)};
        font-size: 24px;
        background: {rgba(current.on_card, 12)};
        border: 1px solid {rgba(current.on_card, 24)};
        border-radius: 10px;
    }}
    """


def notes_editor_qss() -> str:
    current = palette()
    return f"""
    QTextEdit {{
        background: {rgba(current.on_card, 10)};
        border: 1px solid {rgba(current.on_card, 22)};
        border-radius: 10px;
        color: {current.text_soft};
        font-size: 13px;
        padding: 8px;
        selection-background-color: {accent_rgba(125)};
    }}
    QTextEdit:focus {{
        background: {rgba(current.on_card, 14)};
        border: 1px solid {accent_rgba(150)};
    }}
    """


def tooltip_qss() -> str:
    current = palette()
    return f"""
    QLabel {{
        background: {rgba(current.menu_background, 238)};
        border: 1px solid {rgba(current.on_card, 30)};
        border-radius: 8px;
        color: {current.text};
        font-size: 11px;
        padding: 5px 9px;
    }}
    """


def accent_hex_list() -> list[str]:
    return [value for _label, value in ACCENT_PRESETS]
