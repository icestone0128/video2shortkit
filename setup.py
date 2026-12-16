#!/usr/bin/env python3
"""Cross-platform one-step installer & environment checker for video2shortkit.

Designed for Meta Muse (Linux sandbox), macOS, and Windows — no sudo required.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def venv_python(venv_dir: Path) -> Path:
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def run(cmd: list[str], check: bool = True) -> int:
    print("[setup] $", " ".join(cmd))
    r = subprocess.run(cmd)
    if check and r.returncode != 0:
        raise SystemExit(r.returncode)
    return r.returncode


def check_env(py: Path) -> bool:
    code = (
        "import numpy, PIL, faster_whisper, imageio_ffmpeg; "
        "print('CORE_OK ffmpeg=', imageio_ffmpeg.get_ffmpeg_exe())"
    )
    r = subprocess.run([str(py), "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if r.returncode == 0:
        print("[check]", r.stdout.strip())
    else:
        print("[check] Missing core packages:", r.stderr.strip())
        return False
    font = ROOT / "assets/fonts/NotoSansTC-VF.ttf"
    print(f"[check] Font: {'OK' if font.exists() else 'MISSING'} ({font})")
    pw = subprocess.run(
        [str(py), "-c", "from playwright.sync_api import sync_playwright; p=sync_playwright().start(); b=p.chromium.launch(); b.close(); p.stop(); print('PLAYWRIGHT_OK')"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    if pw.returncode == 0:
        print("[check] Renderer: Playwright Chromium ready (SVG high-craft mode)")
    else:
        print("[check] Renderer: Playwright Chromium unavailable -> will auto-use pure-Python Pillow mode")
    return font.exists()


def main() -> int:
    ap = argparse.ArgumentParser(description="Setup video2shortkit environment (cross-platform, no sudo).")
    ap.add_argument("--venv", default=".venv", help="Virtualenv path (default: .venv)")
    ap.add_argument("--use-current-python", action="store_true", help="Install into current Python instead of creating .venv")
    ap.add_argument("--skip-playwright", action="store_true", help="Skip installing Playwright Chromium (use Pillow renderer)")
    ap.add_argument("--check", action="store_true", help="Only verify environment without installing")
    args = ap.parse_args()

    if args.use_current_python:
        py = Path(sys.executable)
    else:
        vdir = ROOT / args.venv
        py = venv_python(vdir)
        if not args.check and not py.exists():
            print(f"[setup] Creating virtual environment at {vdir} ...")
            venv.create(vdir, with_pip=True)

    if args.check:
        ok = check_env(py)
        return 0 if ok else 1

    run([str(py), "-m", "pip", "install", "--upgrade", "pip"])
    run([str(py), "-m", "pip", "install", "-r", str(ROOT / "requirements.txt")])
    run([str(py), str(ROOT / "scripts/fetch_font.py"), "--out-dir", str(ROOT / "assets/fonts")])

    if not args.skip_playwright:
        print("[setup] Attempting Playwright Chromium install (optional; Pillow fallback works if sandbox blocks it)...")
        rc = run([str(py), "-m", "playwright", "install", "chromium"], check=False)
        if rc != 0:
            print("[setup] Playwright Chromium install skipped/failed; pure-Python Pillow renderer will be used.")

    check_env(py)
    print("\n[setup] All set! Next step:")
    print(f"        {py} run.py <your_video.mp4>")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
