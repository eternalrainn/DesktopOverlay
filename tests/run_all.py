"""Run every Desktop Overlay test in its own process.

Each test builds one ``QApplication``; running them in a single interpreter
crashes when the second one is created, so the runner spawns a fresh process
per file.  Usage::

    python tests/run_all.py            # all checks
    python tests/run_all.py slider     # only files matching "slider"
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"

# Order roughly follows the feature history, cheapest checks first.
TEST_FILES = (
    "test_card_edges.py",
    "test_dock_reorder.py",
    "test_dock_resize.py",
    "test_dock_reset.py",
    "test_seek_start.py",
    "check_handle_clip.py",
    "test_volume_latency.py",
    "test_overlay.py",
    "test_new_features.py",
    "test_hotkeys_sparklines.py",
    "test_todo_ui.py",
    "test_theme.py",
    "test_volume_events.py",
)


def main(argv: list[str]) -> int:
    filters = [value.casefold() for value in argv[1:]]
    files = [
        name
        for name in TEST_FILES
        if not filters or any(part in name.casefold() for part in filters)
    ]
    if not files:
        print(f"no tests match {filters!r}")
        return 2

    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT)
    env["PYTHONIOENCODING"] = "utf-8"
    env.setdefault("PYTHONUNBUFFERED", "1")

    failures: list[tuple[str, int, float]] = []
    started_all = time.perf_counter()

    for name in files:
        path = TESTS / name
        if not path.exists():
            print(f"SKIP  {name} (missing)")
            continue
        started = time.perf_counter()
        print(f"\n=== {name} ===", flush=True)
        result = subprocess.run(
            [sys.executable, str(path)],
            cwd=ROOT,
            env=env,
            timeout=300,
        )
        elapsed = time.perf_counter() - started
        if result.returncode == 0:
            print(f"PASS  {name} ({elapsed:.1f}s)")
        else:
            print(f"FAIL  {name} ({elapsed:.1f}s, exit {result.returncode})")
            failures.append((name, result.returncode, elapsed))

    total = time.perf_counter() - started_all
    print("\n" + "-" * 60)
    if failures:
        print(f"{len(failures)} of {len(files)} checks failed in {total:.1f}s:")
        for name, code, elapsed in failures:
            print(f"  - {name}: exit {code} ({elapsed:.1f}s)")
        return 1

    print(f"All {len(files)} checks passed in {total:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
