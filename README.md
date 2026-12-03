# Desktop Overlay

**English** · [Русский](README.ru.md)

A minimal glassmorphism desktop overlay for Windows 10/11. Clock, system
metrics, media controls, a dock and quick notes live on the wallpaper layer:
above your background, behind every normal window, and untouched by `Win+D`.

![Desktop Overlay preview](docs/preview.png)

- **Native desktop pinning** — cards are attached to the `WorkerW` layer via
  WinAPI, so they never cover your apps and do not collapse on `Win+D`.
- **Media without plugins** — SMTC playback, artwork, seek, per-app volume and
  a WASAPI master-volume fallback.
- **Tunable look** — dark/light themes, 50–100% card opacity, per-card opacity,
  mint and black accents.
- **Practical layout** — drag and lock cards, reorder dock icons, bind global
  hotkeys. Portable `config.json`, no installer, autostart off by default.

The interface is currently in Russian. The preview above is rendered from the
real widgets by [`docs/make_preview.py`](docs/make_preview.py), so it contains
no personal desktop data and can be regenerated after visual changes.

---

A minimalist Glassmorphism / Monochrome desktop overlay for Windows. Clock,
system metrics, media, a dock and notes live above the wallpaper but behind all
regular windows, and do not collapse on `Win+D`.

## Running

Requires Windows 10/11 and Python 3.12+.

```powershell
git clone https://github.com/eternalrainn/DesktopOverlay.git
cd DesktopOverlay
python -m pip install -r requirements.txt
python main.py
```

Or use a prebuilt binary: build it as described in [Build](#build) and run
`dist\DesktopOverlay\DesktopOverlay.exe`.

A ready portable build for Windows 10/11 is available under **Releases**:
unzip the archive and run `DesktopOverlay.exe`. On first launch a `config.json`
with default settings appears next to it.

## Data files

Next to `main.py` (or next to the exe after building):

| File | Purpose |
| --- | --- |
| `config.json` | dock app paths, polling intervals, disk warning threshold, font, widget visibility, appearance, hotkeys |
| `layout.json` | widget coordinates and drag-lock state |
| `notes.txt` | quick notes content (autosaved) |
| `overlay.log` | runtime log |

On first launch `config.json` is created automatically: a neutral dock
(browser, explorer, terminal), autostart off. Everything else can be enabled
from the tray menu.

### Example app entry in `config.json`

```json
"browser": {
  "path": "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
  "args": ["--new-window"]
}
```

Environment variables (`%LOCALAPPDATA%`) and arguments are supported. If the
path is not found, the overlay tries the values from `app_fallbacks` and then
shows a tray notification.

### Custom dock icon

Square logos look bad in round dock buttons, so any app can get its own icon
file:

```json
{
  "id": "terminal",
  "name": "Terminal",
  "path": "explorer.exe",
  "args": ["shell:AppsFolder\\Microsoft.WindowsTerminal_8wekyb3d8bbwe!App"],
  "icon": "assets/opencode.png",
  "icon_scale": 1.0
}
```

- `icon` — PNG/SVG/ICO relative to the `config.json` folder (or an absolute
  path); without it the system app icon is used.
- `icon_scale` — icon scale inside the circle, `0.5`–`1.5` (default `1.0`).
- `args` with `shell:AppsFolder\...` launch UWP apps by their AUMID.
- Examples are included: `assets/opencode.png` — a round version of the
  OpenCode logo, and `assets/opencode-glyph.png` — a large white glyph without
  a background.

## Hotkeys

Global shortcuts work even when the overlay is covered by other windows. They
are set in `config.json` under `hotkeys`; an empty string disables a specific
shortcut.

| Action | Default | Key |
| --- | --- | --- |
| Hide/show overlay | `Ctrl+Alt+O` | `toggle_overlay` |
| Lock position | `Ctrl+Alt+L` | `toggle_lock` |
| Reset layout | `Ctrl+Alt+Shift+R` | `reset_layout` |
| Media: play/pause | `Ctrl+Alt+Space` | `media_toggle` |
| Media: next track | `Ctrl+Alt+Right` | `media_next` |
| Media: previous track | `Ctrl+Alt+Left` | `media_previous` |

```json
"hotkeys": {
  "toggle_overlay": "Ctrl+Alt+O",
  "toggle_lock": "Ctrl+Alt+L",
  "reset_layout": "Ctrl+Alt+Shift+R",
  "media_toggle": "Ctrl+Alt+Space",
  "media_next": "Ctrl+Alt+Right",
  "media_previous": "Ctrl+Alt+Left"
}
```

Modifiers `Ctrl`, `Alt`, `Shift` and `Win` are supported, along with the keys
`A–Z`, `0–9`, `F1–F24`, `Space`, `Tab`, `Enter`, `Insert`, `Delete`, `Home`,
`End`, `PageUp`, `PageDown` and the arrow keys. A modifier is required. If a
combination is already taken by another app, it is skipped: the reason goes to
`overlay.log` and a toast notification, and the active shortcuts are listed in
the tray under **Hotkeys**. Media hotkeys control the current SMTC session
regardless of whether the overlay is visible.

## Appearance

Theme, opacity and accent switch live from the tray:
**Appearance → Theme / Opacity / Accent**. No restart is needed — cards, menus,
sliders and icons recolor immediately, and the choice is saved to
`config.json`.

| Setting | Values | Default |
| --- | --- | --- |
| `theme` | `dark`, `light` | `dark` |
| `opacity` | `50`, `60`, `70`, `80`, `90`, `100`% | `0.8` |
| `accent` | `#8AB4F8`, `#8FE3C0`, `#C3A6FF`, `#FFC77D`, `#E6E7EE`, `#7D838C`, `#474C55`, `#000000` | `#8AB4F8` |
| `opacity_overrides` | card → `0.5`…`1.0` | none |

```json
"appearance": {
  "theme": "dark",
  "opacity": 0.8,
  "accent": "#8AB4F8",
  "opacity_overrides": {
    "media": 1.0
  }
}
```

Opacity only changes the card background: text and icons stay opaque and
readable. The tray level is shared by all cards; to make one card denser or
more transparent, right-click it and choose **Card opacity**. The **Same as
other cards** item restores the shared level. Per-card values are saved in
`opacity_overrides` and survive restarts. The accent is used for active media
buttons, slider fills, the notes field border and running-app indicators in the
dock. For the light theme the list includes neutral **Gray**, **Dark gray** and
**Black** — they stay visible on white cards, unlike the near-white
**Monochrome**.

## Metrics

The metrics card shows CPU, RAM, network speed and free space on `C:`. CPU, RAM
and network are drawn as compact sparklines: about a minute of history at a
1.5 s polling interval. For network the graph shows total traffic, while `↓`/`↑`
are the current speeds in MB/s. The disk is highlighted orange when free space
drops below `disk_warning_gb`.

## Controls

- Drag a card by any empty spot or its caption.
- Buttons, the notes text field and sliders do not start a drag.
- Tray icon: lock position, reload configuration, quit.
- The tray has a **Reset layout** item — returns all widgets to their default
  positions (with confirmation).
- The tray has a **Widgets** item — hide or restore the clock, metrics, notes,
  media and dock. The state is saved in `config.json` (`visible_widgets`) and
  survives restarts.
- The tray has **Appearance** — dark/light theme, 50–100% opacity and eight
  accents, including gray, dark gray and black for the light theme. Changes
  apply instantly.
- Right-clicking a card opens **Card opacity**: set an individual level or
  return to the shared one. The setting is saved in `config.json`.
- Changes to `config.json` and `layout.json` are applied with **Reload
  config**.
- Dock icons are reordered by dragging: pull an icon left or right, the others
  shift live, and the new order is saved to `config.json` immediately. A normal
  click still launches the app or focuses its window.
- Media and dock buttons reveal a background on hover and shrink slightly on
  press; a dragged card lifts slightly: its background and border brighten and
  the content shifts a couple of pixels.
- Artwork and track text change with a short fade (~220 ms total).
- The slider moves locally every 100 ms during playback and syncs with SMTC as
  data arrives; a manual seek applies the new position immediately. While
  grabbed, the handle grows, highlights with the accent and eases back after
  release; at the edges (0% and 100%) it stays fully visible. Seeking to the
  very beginning restarts the track from zero.
- Clicking a dock icon again focuses the already open window instead of
  launching a duplicate. For UWP entries you can set `window_title`, for
  regular exes — `window_process`.
- The dock panel expands and shrinks around its center as icons are added or
  removed, rather than to one side; the new size is saved in `layout.json`.
  Resetting and reloading the layout also keep the panel center, even if the
  icon count changed in the meantime.
- A second instance cannot run: an already running instance is detected via a
  named mutex, and a repeated launch shows a message and exits.
- The tray has an **About** item with the version; the version is set in
  `APP_VERSION` (`overlay/config.py`).

## Reliability

- A corrupted `config.json` or `layout.json` is never silently overwritten: a
  `*.bad` copy is kept next to it, defaults are loaded, and a tray notification
  appears.
- `layout.json` stores the screen size. When the resolution, monitor or DPI
  changes, widgets keep their edge/center anchoring and always stay within the
  nearest screen; the layout is recalculated automatically.
- `overlay.log` rotates (512 KB, 2 archived copies); unhandled exceptions and
  media stream errors are written to the log.

## Tests

The repository contains 13 regression checks (cards, dock, slider, themes,
volume, hotkeys). They run in separate processes because Qt does not support
multiple `QApplication` instances in one interpreter:

```powershell
python tests/run_all.py          # whole suite
python tests/run_all.py dock     # only checks with "dock" in the name
```

Details and the coverage table are in [tests/README.md](tests/README.md).
`test_volume_events.py` creates a silent WAV and requires a default audio
device; the other checks work without sound.

## Build

```powershell
pyinstaller DesktopOverlay.spec --noconfirm
```

Configuration and layout are not embedded into the build: on first launch the
exe creates its own `config.json` next to itself with default values.

## Technical details

- Windows are frameless, `Qt.Tool`, `WA_TranslucentBackground`, with no taskbar
  icon.
- Via WinAPI (`Progman` → `WorkerW`) the windows get `WorkerW` as their native
  owner (`GWLP_HWNDPARENT`) and are placed at the bottom of the z-order: above
  the wallpaper, below desktop icons and other apps.
- Direct `SetParent` on `WorkerW` is not used: Qt `WS_EX_LAYERED` child windows
  are not rendered by Windows. Ownership keeps translucency and prevents the
  windows from collapsing on `Win+D`.
- Right above the wallpaper the windows are pinned with
  `SetWindowPos(..., HWND_BOTTOM)`; `WS_EX_TOPMOST` is removed, and
  `WS_EX_NOACTIVATE` and `WS_EX_TOOLWINDOW` are added. There is no timer-based
  collapse workaround, and focus is not captured (except for an explicit click
  on the notes field).
- The full-screen base layer has `WS_EX_TRANSPARENT`, so clicks on empty areas
  pass through to the desktop. Widgets are separate interactive windows.
- Media sessions are read via `winsdk` (`Windows.Media.Control`) in a background
  asyncio thread; back/play-pause/forward and seek commands are sent to the same
  thread.
- Artwork comes from the SMTC media `thumbnail`, is cached by track title and
  drawn as a square with rounded corners. The seek slider supports
  click-anywhere and dragging; the position is converted to 100-nanosecond
  ticks.
- Volume changes the current player's audio session (WASAPI). The speaker icon
  follows the level instantly — while dragging, clicking the slider, using the
  wheel or keys. External changes arrive as `IAudioSessionEvents` push
  notifications, with 250 ms polling as a fallback.
- If an app has no audio session of its own (e.g. UWP), the card shows and
  controls the master device volume, just like the system mixer slider.

## License

The project is distributed under the **GNU General Public License v3.0** — see
[LICENSE](LICENSE).

This choice is deliberate: the app uses PyQt6, which is available under GPLv3
or a commercial Riverbank license. By publishing Desktop Overlay under GPLv3 we
comply with PyQt6's terms and keep the project free. If you need a different
license, replace PyQt6 with PySide6 (LGPLv3) and update this file.
