#!/usr/bin/env python3
"""Download open-source Noto Sans TC variable font (SIL OFL 1.1) into assets/fonts/."""
from __future__ import annotations

import argparse
import sys
import urllib.request
from pathlib import Path

FONT_URL = "https://raw.githubusercontent.com/google/fonts/main/ofl/notosanstc/NotoSansTC%5Bwght%5D.ttf"
OFL_URL = "https://raw.githubusercontent.com/google/fonts/main/ofl/notosanstc/OFL.txt"


def ensure_font(dest_dir: Path) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    font_path = dest_dir / "NotoSansTC-VF.ttf"
    ofl_path = dest_dir / "OFL.txt"
    if font_path.exists() and font_path.stat().st_size > 1_000_000:
        return font_path
    print(f"[font] Downloading Noto Sans TC (SIL OFL 1.1) -> {font_path} ...")
    urllib.request.urlretrieve(FONT_URL, font_path)
    if not ofl_path.exists():
        try:
            urllib.request.urlretrieve(OFL_URL, ofl_path)
        except Exception:
            pass
    print(f"[font] Ready: {font_path} ({font_path.stat().st_size / 1_048_576:.1f} MB)")
    return font_path


def main() -> int:
    ap = argparse.ArgumentParser(description="Fetch local Noto Sans TC variable font.")
    ap.add_argument("--out-dir", default="assets/fonts", help="Target directory for font files")
    args = ap.parse_args()
    ensure_font(Path(args.out_dir))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
