# Copied unchanged from whaleyxbt/claude-motion `sfx/__init__.py` at commit 6f80380
# (MIT License, Copyright (c) 2026 whaleyxbt; full text in LICENSE beside this file).
# code-animation-video drives it through scripts/sfx_synth.py; the `python3 -m sfx` usage in the
# docstring below is upstream's layout (its cue-sheet runner is not included here).
"""Procedural sound design for motion graphics. Pure Python stdlib, 48 kHz stereo.

    python3 -m sfx sfx/cues/effort.py      render a cue sheet to WAV
    python3 -m sfx --list                  list the sound generators
"""

import sys

# Windows consoles and pipes default to cp1252, which cannot print the arrows and
# minus signs these scripts use. Any script that imports sfx gets UTF-8 output.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure") and (_stream.encoding or "").lower() != "utf-8":
        _stream.reconfigure(encoding="utf-8")

from .mix import Mix
from .synth import SR

__all__ = ["Mix", "SR"]
