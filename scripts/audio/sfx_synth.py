#!/usr/bin/env python3
"""Synthesize UI sounds, whooshes and hits offline, from code (no download, no upload, no key).

The generators live in `scripts/sfx_engine/`, copied from whaleyxbt/claude-motion `sfx/` (MIT,
licence in that folder). They are pure Python standard library, 48 kHz, and seeded, so the same
command always writes the same file. This script is the skill's command line for them:

    sfx_synth.py list                                   # every generator and what it is for
    sfx_synth.py one click --out click.wav              # one sound, peak-normalized
    sfx_synth.py one whoosh dur=0.6 f0=300 f1=3200 --out whoosh.wav
    sfx_synth.py one chime "freqs=[523.25,659.25,783.99]" --out chime.wav
    sfx_synth.py cues cues.json --out sfx.wav           # a whole cue sheet, mastered to -14 LUFS

`one` arguments are NAME=VALUE; a value is read as JSON (numbers, lists), otherwise as text.
A cue sheet is JSON:

    {"duration": 12, "seed": 11, "target_lufs": -14,
     "cues": [{"t": 1.2, "sound": "whoosh", "args": {"dur": 0.5, "f0": 400, "f1": 2400},
               "gain": 0.2, "pan": -0.3},
              {"t": 3.0, "sound": "pop", "args": {"f0": 900, "f1": 380}, "gain": 0.3},
              {"sound": "typing", "start": 4, "end": 5.5, "chars": 12},
              {"t": 0, "sound": "pad", "args": {"duration": 12, "chords": [[0, [220, 277.18, 329.63]]]},
               "volume": [[0, 0], [1, 1], [11, 1], [12, 0]], "gain": 0.03}]}

`gain` defaults to 0.25 and `pan` to 0 (-1 left, +1 right; a pan beyond that is held at the edge
with a WARN). `pad` is placed as stereo and takes an optional `volume` curve of [time, level]
points. A cue whose `t` is outside 0..duration is skipped with a WARN; a sheet with nothing left to
mix, or a `one` sound of 0 samples, stops with exit code 2. `cues` prints `check_render_beats=` with
every placed one-shot cue time, ready for `check_render.py --beats`. The engine has no cue-sheet runner for
Python files here: cue sheets are data, never code.

Order of sound sources in this skill: this engine first for UI clicks, pops, blips, chimes,
whooshes, risers and the one impact; `media-asset-kit` `media_kit.py sfx` for recorded real-world
sounds (doors, footsteps, crowds); `synth_score.py` or MiniMax Music 3 for a music bed.
"""

from __future__ import annotations

import argparse
import inspect
import json
import math
from pathlib import Path
import random
import struct
import sys
import wave

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sfx_engine import synth  # noqa: E402
from sfx_engine.mix import Mix  # noqa: E402

SR = synth.SR
# keys each kind of cue actually reads; anything else on that cue is reported, never silently dropped
KIND_KEYS = {
    "typing": {"sound", "start", "end", "chars"},
    "pad": {"sound", "t", "args", "gain", "volume"},
    "one-shot": {"sound", "t", "args", "gain", "pan"},
}
CUE_KEYS = set().union(*KIND_KEYS.values())
HELPERS = {"bandnoise", "envelope"}  # building blocks, not sounds you place on their own
SPECIAL = {"typing"}  # cue-sheet only: Mix.typing


def generators() -> dict:
    """name -> function for every sound generator in the engine."""
    return {name: fn for name, fn in inspect.getmembers(synth, inspect.isfunction)
            if fn.__module__ == synth.__name__ and not name.startswith("_") and name not in HELPERS}


def describe() -> list[dict]:
    rows = []
    for name, fn in sorted(generators().items()):
        doc = (fn.__doc__ or "").strip().splitlines()
        rows.append({"name": name, "signature": f"{name}{inspect.signature(fn)}", "use": doc[0] if doc else ""})
    return rows


def parse_value(text: str):
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def parse_pairs(pairs: list[str]) -> dict:
    out = {}
    for pair in pairs:
        name, eq, value = pair.partition("=")
        if not eq or not name:
            raise ValueError(f"argument {pair!r} is not NAME=VALUE")
        out[name] = parse_value(value)
    return out


def call(name: str, args: dict):
    """Run one generator with checked arguments; raises ValueError with a readable reason."""
    table = generators()
    if name not in table:
        raise ValueError(f"unknown sound {name!r}; choose one of: {', '.join(sorted(table))}")
    fn = table[name]
    try:
        inspect.signature(fn).bind(**args)
    except TypeError as exc:
        raise ValueError(f"{name}{inspect.signature(fn)}: {exc}") from None
    return fn(**args)


def write_stereo(path: Path, left: list[float], right: list[float]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = bytearray()
    for a, b in zip(left, right):
        frames += struct.pack("<hh", round(max(-1.0, min(1.0, a)) * 32767),
                              round(max(-1.0, min(1.0, b)) * 32767))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(bytes(frames))


def clamp_pan(pan: float, label: str) -> tuple[float, str | None]:
    """Pan held to -1..+1 (beyond that the equal-power law flips one channel's sign), with a warning."""
    if -1.0 <= pan <= 1.0:
        return pan, None
    held = max(-1.0, min(1.0, pan))
    return held, f"{label}: pan {pan:g} is outside -1..+1 and is held at {held:g}"


def render_one(name: str, args: dict, peak_db: float = -3.0, pan: float = 0.0, seed: int = 11):
    """(left, right) for one sound, panned with equal power and scaled so its peak sits at peak_db."""
    random.seed(seed)
    result = call(name, args)
    left, right = result if name == "pad" else (None, None)
    if not len(left if left is not None else result):
        raise ValueError(f"{name} with {args} produced 0 samples; give it a length above 0")
    if left is None:
        ang = (clamp_pan(pan, name)[0] + 1) * math.pi / 4
        left = [s * math.cos(ang) for s in result]
        right = [s * math.sin(ang) for s in result]
    peak = max([abs(v) for v in left + right] or [0.0])
    if peak > 0:
        scale = 10 ** (peak_db / 20) / peak
        left = [v * scale for v in left]
        right = [v * scale for v in right]
    return left, right


def load_cues(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("cues"), list):
        raise ValueError("a cue sheet is a JSON object with a \"cues\" list")
    if not isinstance(data.get("duration"), (int, float)) or data["duration"] <= 0:
        raise ValueError("the cue sheet needs \"duration\" in seconds (> 0)")
    return data


def render_cues(data: dict) -> tuple[Mix, list[float], list[str]]:
    """Place every cue on a Mix (not yet mastered). Returns the mix, one-shot times and warnings."""
    duration = float(data["duration"])
    mix = Mix(duration, seed=int(data.get("seed", 11)))
    times, warnings = [], []
    for i, cue in enumerate(data["cues"]):
        if not isinstance(cue, dict) or "sound" not in cue:
            raise ValueError(f"cue {i}: needs a \"sound\"")
        sound = cue["sound"]
        kind = sound if sound in ("typing", "pad") else "one-shot"
        unknown = sorted(set(cue) - CUE_KEYS)
        if unknown:  # a misspelt key used to vanish silently, so its argument kept its default
            warnings.append(f"cue {i} ({sound}): unknown key(s) {', '.join(unknown)} ignored; generator "
                            "arguments go under \"args\"")
        unused = sorted((set(cue) & CUE_KEYS) - KIND_KEYS[kind])
        if unused:  # valid on another kind of cue, ignored on this one (e.g. "start" on a click, "pan" on a pad)
            warnings.append(f"cue {i} ({sound}): {', '.join(unused)} ignored; a {kind} cue reads only "
                            + ", ".join(sorted(KIND_KEYS[kind] - {"sound"})))
        gain = float(cue.get("gain", 0.25))
        if sound == "typing":
            start, end, chars = float(cue["start"]), float(cue["end"]), int(cue["chars"])
            if end <= start or chars < 1:
                raise ValueError(f"cue {i}: typing needs end > start and chars >= 1")
            if start >= duration:
                warnings.append(f"cue {i} (typing) starts at {start}s, past the {duration}s sheet, and is skipped")
                continue
            mix.typing(start, end, chars)
            continue
        if "t" not in cue:
            warnings.append(f"cue {i} ({sound}) has no \"t\" and is placed at 0 s")
        t = float(cue.get("t", 0))
        if not 0 <= t < duration:  # not placed, not counted, not handed to check_render as a beat
            warnings.append(f"cue {i} ({sound}) at {t}s is outside 0-{duration}s and is skipped")
            continue
        args = dict(cue.get("args", {}))
        if sound == "pad":
            if "volume" in cue:
                args["volume"] = synth.envelope([tuple(p) for p in cue["volume"]])
            left, right = call("pad", args)
            mix.put_stereo(t, left, right, gain)
            continue
        pan, warning = clamp_pan(float(cue.get("pan", 0.0)), f"cue {i} ({sound})")
        if warning:
            warnings.append(warning)
        mix.put(t, call(sound, args), gain, pan)
        times.append(round(t, 3))
    return mix, sorted(set(times)), warnings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], epilog="See the module doc "
                                     "(head of this file) for the cue-sheet format.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_list = sub.add_parser("list", help="list the generators")
    p_list.add_argument("--json", action="store_true")
    p_one = sub.add_parser("one", help="render one sound to a WAV")
    p_one.add_argument("sound")
    p_one.add_argument("args", nargs="*", help="NAME=VALUE generator arguments (VALUE read as JSON)")
    p_one.add_argument("--out", type=Path, required=True)
    p_one.add_argument("--peak-db", type=float, default=-3.0, help="peak level of the file (dBFS)")
    p_one.add_argument("--pan", type=float, default=0.0)
    p_one.add_argument("--seed", type=int, default=11)
    p_cues = sub.add_parser("cues", help="render a JSON cue sheet, mastered")
    p_cues.add_argument("sheet", type=Path)
    p_cues.add_argument("--out", type=Path, required=True)
    p_cues.add_argument("--lufs", type=float, help="loudness target (default: the sheet's target_lufs, else -14)")
    args = parser.parse_args(argv)

    if args.cmd == "list":
        rows = describe()
        if args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        else:
            for row in rows:
                print(f"{row['signature']}\n    {row['use']}")
        return 0
    try:
        if args.cmd == "one":
            warning = clamp_pan(args.pan, "--pan")[1]
            if warning:
                print(f"WARN: {warning}")
            left, right = render_one(args.sound, parse_pairs(args.args), args.peak_db, args.pan, args.seed)
            write_stereo(args.out, left, right)
            print(f"wrote {args.out}: {args.sound}, {len(left) / SR:.3f}s, {SR} Hz stereo, peak {args.peak_db} dBFS")
            return 0
        data = load_cues(args.sheet)
        mix, times, warnings = render_cues(data)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        print(f"STOP: {exc}", file=sys.stderr)
        return 2
    for line in warnings:
        print(f"WARN: {line}")
    if not any(mix.left) and not any(mix.right):
        print("STOP: nothing to mix: the cue sheet has no sound inside 0-"
              f"{data['duration']}s (empty, or every cue is outside it)", file=sys.stderr)
        return 2
    target = args.lufs if args.lufs is not None else float(data.get("target_lufs", -14.0))
    stats = mix.master(target_lufs=target)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    mix.write(str(args.out))
    print(f"wrote {args.out}: {data['duration']}s, {mix.count} sounds, {stats['lufs']:.1f} LUFS, "
          f"true peak {stats['peak_db']:.1f} dBFS")
    print("check_render_beats=" + ",".join(f"{t:g}" for t in times))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
