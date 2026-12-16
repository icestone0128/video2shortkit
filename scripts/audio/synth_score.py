#!/usr/bin/env python3
"""Write an original, licence-free music bed with optional accents.

Use it only when the user supplied no song or narration, the video still
needs sound, and MiniMax Music 3 cannot be used (it is tried first; see
references/production-workflow.md). The score is generated from a chord loop,
so it carries no third-party rights. A JSON sidecar lists the exact beat and
bar times, which lets the composition land motion on the beat.

    synth_score.py --duration 32 --mood warm --hits 0.5,30 --whoosh 8,16,24 --out score.wav

Moods: warm (pad + soft plucks), bright (busier plucks), calm (pad, sparse
notes), playful (staccato plucks + light ticks).
Needs only Python 3.9+ (standard library).
"""

from __future__ import annotations

import argparse
from array import array
import json
import math
from pathlib import Path
import random
import wave
import sys
sys.stdout.reconfigure(errors="replace")  # never crash printing Chinese or accented names on a non-UTF-8 console

RATE = 44100
KEYS = {"C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5, "F#": 6,
        "Gb": 6, "G": 7, "G#": 8, "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11}
PROGRESSIONS = {
    "major": [[0, 4, 7], [7, 11, 14], [9, 12, 16], [5, 9, 12]],   # I  V  vi IV
    "minor": [[0, 3, 7], [8, 12, 15], [3, 7, 10], [10, 14, 17]],  # i  VI III VII
}
MOODS = {
    #           pad   bass  pluck  pluck_step  staccato  ticks
    "warm":    (0.20, 0.16, 0.11, 1.0,        False,    False),
    "bright":  (0.14, 0.18, 0.15, 0.5,        False,    False),
    "calm":    (0.24, 0.10, 0.09, 2.0,        False,    False),
    "playful": (0.11, 0.18, 0.16, 0.5,        True,     True),
}


def freq(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


class Mix:
    def __init__(self, seconds: float) -> None:
        self.n = int(seconds * RATE) + 1
        self.left = array("d", bytes(8 * self.n))
        self.right = array("d", bytes(8 * self.n))

    def add(self, wave_data: list[float], at: float, pan: float = 0.0) -> None:
        """Mix a mono note in at time `at` with pan -1 (left) .. 1 (right)."""
        start = int(at * RATE)
        gl = math.cos((pan + 1) * math.pi / 4) * math.sqrt(2)
        gr = math.sin((pan + 1) * math.pi / 4) * math.sqrt(2)
        left, right = self.left, self.right
        stop = min(self.n, start + len(wave_data))
        for i in range(max(0, start), stop):
            s = wave_data[i - start]
            left[i] += s * gl
            right[i] += s * gr


_cache: dict = {}


def tone(midi: float, seconds: float, partials, attack: float, release: float, tau: float | None) -> list[float]:
    key = (round(midi, 3), round(seconds, 3), tuple(partials), attack, release, tau)
    if key in _cache:
        return _cache[key]
    n = int(seconds * RATE)
    f = freq(midi)
    steps = [2 * math.pi * f * mult / RATE for mult, _ in partials]
    amps = [amp for _, amp in partials]
    a_n, r_n = max(1, int(attack * RATE)), max(1, int(release * RATE))
    decay = math.exp(-1.0 / (tau * RATE)) if tau else 1.0
    out, env_decay = [], 1.0
    for i in range(n):
        s = 0.0
        for step, amp in zip(steps, amps):
            s += amp * math.sin(step * i)
        env = min(1.0, i / a_n) * min(1.0, (n - i) / r_n) * env_decay
        env_decay *= decay
        out.append(s * env)
    _cache[key] = out
    return out


def noise_sweep(seconds: float, rng: random.Random) -> list[float]:
    n = int(seconds * RATE)
    out, y = [], 0.0
    for i in range(n):
        x = rng.uniform(-1, 1)
        pos = i / n
        coeff = 0.02 + 0.35 * math.sin(math.pi * pos) ** 2
        y += coeff * (x - y)
        out.append(y * math.sin(math.pi * pos) ** 1.5)
    return out


def tick(rng: random.Random) -> list[float]:
    n = int(0.03 * RATE)
    prev, out = 0.0, []
    for i in range(n):
        x = rng.uniform(-1, 1)
        out.append((x - prev) * (1 - i / n) ** 3)
        prev = x
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--duration", type=float, required=True, help="seconds; match the picture")
    parser.add_argument("--out", type=Path, required=True, help="output .wav")
    parser.add_argument("--bpm", type=float, default=84.0)
    parser.add_argument("--key", default="C", choices=sorted(KEYS))
    parser.add_argument("--mode", default="major", choices=sorted(PROGRESSIONS))
    parser.add_argument("--mood", default="warm", choices=sorted(MOODS))
    parser.add_argument("--hits", default="", help="comma-separated bell accent times (s)")
    parser.add_argument("--whoosh", default="", help="comma-separated transition times (s)")
    parser.add_argument("--fade-in", type=float, default=1.0)
    parser.add_argument("--fade-out", type=float, default=2.5)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    if args.duration <= 0:
        raise SystemExit("STOP: --duration must be positive")

    rng = random.Random(args.seed)
    pad_amp, bass_amp, pluck_amp, pluck_step, staccato, ticks = MOODS[args.mood]
    beat = 60.0 / args.bpm
    bar = 4 * beat
    root = 48 + KEYS[args.key]
    chords = PROGRESSIONS[args.mode]
    mix = Mix(args.duration + 3.0)
    bars = math.ceil(args.duration / bar)

    pad_partials = ((1, 1.0), (2, 0.35), (3, 0.12))
    pluck_partials = ((1, 1.0), (2, 0.5), (3, 0.22), (4, 0.1))
    bell_partials = ((1, 1.0), (2.0, 0.45), (3.01, 0.22), (4.2, 0.1))

    bar_times = []
    for b in range(bars):
        t0 = b * bar
        bar_times.append(round(t0, 4))
        chord = chords[0] if b == bars - 1 else chords[b % len(chords)]
        for k, interval in enumerate(chord):
            note = tone(root + 12 + interval, bar + 0.9, pad_partials, 0.5, 0.9, None)
            mix.add([s * pad_amp / 1.5 for s in note] if k else [s * pad_amp / 1.3 for s in note],
                    t0, pan=(-0.35, 0.0, 0.35)[k])
        bass_len = beat * (1.0 if staccato else 2.0)
        for half in (0, 2):
            note = tone(root - 12 + chord[0], bass_len, ((1, 1.0), (2, 0.25)), 0.02, 0.15, None)
            mix.add([s * bass_amp for s in note], t0 + half * beat)
        steps = int(4 / pluck_step)
        pattern = [0, 1, 2, 1, 2, 0, 1, 2]
        for j in range(steps):
            at = t0 + j * pluck_step * beat + rng.uniform(-0.004, 0.004)
            interval = chord[pattern[j % len(pattern)]] + (12 if rng.random() < 0.2 else 0)
            length = 0.25 if staccato else 0.9
            note = tone(root + 24 + interval, length, pluck_partials, 0.004, 0.05, 0.28)
            mix.add([s * pluck_amp for s in note], at, pan=rng.uniform(-0.3, 0.3))
        if ticks:
            for j in (1, 3):
                mix.add([s * 0.05 for s in tick(rng)], t0 + j * beat, pan=0.2)

    def parse(text: str) -> list[float]:
        return [float(t) for t in text.split(",") if t.strip()]

    hits, whooshes = parse(args.hits), parse(args.whoosh)
    for t in hits:
        note = tone(root + 36, 2.6, bell_partials, 0.003, 0.3, 1.1)
        mix.add([s * 0.10 for s in note], max(0.0, t), pan=0.15)
    for t in whooshes:
        sweep = noise_sweep(0.9, rng)
        mix.add([s * 0.18 for s in sweep], max(0.0, t - 0.6))

    n = int(args.duration * RATE)
    fade_in, fade_out = int(args.fade_in * RATE), int(args.fade_out * RATE)
    left, right = mix.left, mix.right
    peak, acc = 1e-9, 0.0
    for i in range(n):
        g = min(1.0, i / fade_in if fade_in else 1.0, (n - i) / fade_out if fade_out else 1.0)
        left[i] *= g
        right[i] *= g
        peak = max(peak, abs(left[i]), abs(right[i]))
        acc += left[i] * left[i] + right[i] * right[i]
    rms = math.sqrt(acc / (2 * n)) or 1e-9
    gain = min(10 ** (-18 / 20) / rms, 0.89 / peak)
    pcm = array("h", bytes(4 * n))
    for i in range(n):
        pcm[2 * i] = int(max(-1.0, min(1.0, left[i] * gain)) * 32767)
        pcm[2 * i + 1] = int(max(-1.0, min(1.0, right[i] * gain)) * 32767)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(args.out), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes(pcm.tobytes())

    sidecar = args.out.with_suffix(".json")
    sidecar.write_text(json.dumps({
        "file": args.out.name, "duration_s": round(n / RATE, 3), "bpm": args.bpm,
        "key": args.key, "mode": args.mode, "mood": args.mood, "seed": args.seed,
        "beat_s": round(beat, 4), "bar_s": round(bar, 4), "bar_times": bar_times,
        "beat_times": [round(i * beat, 4) for i in range(int(args.duration / beat) + 1)],
        "hits": hits, "whoosh": whooshes,
        "licence": "original output of synth_score.py; no third-party material",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"score={args.out} duration_s={n / RATE:.3f} bpm={args.bpm} bars={bars} sidecar={sidecar}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
