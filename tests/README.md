# Tests

Headless-ish regression checks for Desktop Overlay.  They are plain Python
scripts (no pytest dependency): each file builds one `QApplication`, asserts
its expectations and prints `... PASSED` on success.

## Run everything

```powershell
python tests/run_all.py
```

The runner spawns a separate process per file because Qt does not support
multiple `QApplication` instances in one interpreter.  It sets
`PYTHONPATH` to the repository root and `PYTHONIOENCODING=utf-8` for you.

Filter by name if you are iterating on one area:

```powershell
python tests/run_all.py dock
python tests/run_all.py slider
```

## Run a single file

```powershell
$env:PYTHONPATH = (Get-Location).Path
$env:PYTHONIOENCODING = "utf-8"
python tests/test_dock_reset.py
```

## What is covered

| File | Checks |
| --- | --- |
| `test_card_edges.py` | No painted band/shadow in the 12 px transparent card border, rounded corners |
| `test_dock_reorder.py` | Drag-reorder persists, rebuild keeps order, plain click still launches |
| `test_dock_resize.py` | Dock grows/shrinks by icon count and stays centred |
| `test_dock_reset.py` | Stale saved width refits, reset/reload keep the dock centred |
| `test_seek_start.py` | Seek-to-start guard, grab animation, black accent preset |
| `check_handle_clip.py` | Slider handle is not clipped at 0/50/100% in idle/hover/grabbed states |
| `test_volume_latency.py` | Volume glyph reacts immediately, 180 ms poll guard, 250 ms polling |
| `test_overlay.py` | Idle media events emitted once, repeated empty values ignored, visibility round-trip |
| `test_new_features.py` | Neutral three-item defaults, dock buttons, volume UI only with a track |
| `test_hotkeys_sparklines.py` | Hotkey parsing/registration conflicts, sparklines, system card size |
| `test_todo_ui.py` | Timeline interpolation, seek, stale poll guard, dock icons |
| `test_theme.py` | Palette/normalization, both themes at 50–100%, per-card opacity, tray menu |
| `test_volume_events.py` | WASAPI push events, master-volume fallback, media card follows events |

`test_volume_events.py` plays a silent WAV so Windows exposes an audio session;
it is the only test that needs a working default output device.

Screenshots produced by the tests go to the system temp directory
(`desktop_overlay_theme_shots`, `desktop_overlay_system_widget.png`,
`slider_edges_8x.png`).  Nothing is written into the repository.
