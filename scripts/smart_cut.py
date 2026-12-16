#!/usr/bin/env python3
"""Pure Python + FFmpeg silence-trimming jump-cut tool (zero extra binary dependencies).

Detects silent gaps via ffmpeg `silencedetect`, keeps speech spans with a natural margin,
and concatenates them into a clean constant-frame-rate (30 fps) MP4.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path
from typing import List, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ffmpeg_utils import get_ffmpeg, probe_media


def detect_speech_spans(
    input_path: Path,
    noise_db: float = -32.0,
    min_silence: float = 0.35,
    margin: float = 0.10,
    head_pad: float = 0.30,
    tail_pad: float = 0.60,
    trim_start: float = 0.0,
    trim_end: float | None = None,
) -> List[Tuple[float, float]]:
    ffmpeg = get_ffmpeg()
    info = probe_media(input_path)
    total_dur = float(info["duration"])
    clip_start = max(0.0, trim_start)
    clip_end = min(total_dur, trim_end) if trim_end is not None else total_dur

    cmd = [
        ffmpeg, "-ss", f"{clip_start:.3f}", "-to", f"{clip_end:.3f}",
        "-i", str(input_path),
        "-af", f"silencedetect=noise={noise_db}dB:d={min_silence}",
        "-f", "null", "-",
    ]
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    silences: List[Tuple[float, float]] = []
    cur_start = None
    for line in r.stderr.splitlines():
        m_s = re.search(r"silence_start:\s*([-\d.]+)", line)
        if m_s:
            cur_start = float(m_s.group(1))
        m_e = re.search(r"silence_end:\s*([-\d.]+)", line)
        if m_e and cur_start is not None:
            silences.append((cur_start, float(m_e.group(1))))
            cur_start = None
    sub_dur = max(0.0, clip_end - clip_start)
    if cur_start is not None:
        silences.append((cur_start, sub_dur))

    # Invert silences into speech spans with padding margin
    speech: List[Tuple[float, float]] = []
    cursor = 0.0
    for s_start, s_end in silences:
        if s_start > cursor + 0.05:
            speech.append((max(0.0, cursor - margin), min(sub_dur, s_start + margin)))
        cursor = max(cursor, s_end)
    if sub_dur > cursor + 0.05:
        speech.append((max(0.0, cursor - margin), sub_dur))

    if not speech:
        return [(clip_start, clip_end)]

    # Merge overlapping spans and shift back to original timeline
    merged: List[Tuple[float, float]] = []
    for a, b in speech:
        a_abs, b_abs = round(clip_start + a, 3), round(clip_start + b, 3)
        if merged and a_abs <= merged[-1][1] + 0.05:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b_abs))
        else:
            merged.append((a_abs, b_abs))
    merged = drop_trailing_noise_spans(merged)
    # Preserve natural breathing room at video head and tail so opening/closing don't feel abrupt
    if merged:
        merged[0] = (round(max(clip_start, merged[0][0] - head_pad), 3), merged[0][1])
        merged[-1] = (merged[-1][0], round(min(clip_end, merged[-1][1] + tail_pad), 3))
    return merged


def drop_trailing_noise_spans(spans: List[Tuple[float, float]]) -> List[Tuple[float, float]]:
    """Drop tiny trailing spans after a long silence (end click/noise at file end).

    Without this, a 0.1-0.3s noise blip after several seconds of silence is
    treated as the last speech span, tail_pad is capped by clip_end, and the
    intended closing pause disappears.
    """
    spans = list(spans)
    while len(spans) > 1 and spans[-1][1] - spans[-1][0] < 0.30 and spans[-1][0] - spans[-2][1] > 1.0:
        spans.pop()
    return spans


def smart_cut(
    input_path: Path,
    out_path: Path,
    noise_db: float = -32.0,
    min_silence: float = 0.35,
    margin: float = 0.10,
    head_pad: float = 0.30,
    tail_pad: float = 0.60,
    trim_start: float = 0.0,
    trim_end: float | None = None,
    fps: int = 30,
) -> float:
    ffmpeg = get_ffmpeg()
    spans = detect_speech_spans(
        input_path,
        noise_db=noise_db,
        min_silence=min_silence,
        margin=margin,
        head_pad=head_pad,
        tail_pad=tail_pad,
        trim_start=trim_start,
        trim_end=trim_end,
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)

    # Build FFmpeg concat filter_complex
    parts = []
    concat_in = []
    for i, (s, e) in enumerate(spans):
        parts.append(f"[0:v]trim=start={s:.3f}:end={e:.3f},setpts=PTS-STARTPTS,fps={fps}[v{i}]")
        parts.append(f"[0:a]atrim=start={s:.3f}:end={e:.3f},asetpts=PTS-STARTPTS[a{i}]")
        concat_in.append(f"[v{i}][a{i}]")
    parts.append(f"{''.join(concat_in)}concat=n={len(spans)}:v=1:a=1[vout][aout]")
    fc = ";".join(parts)

    cmd = [
        ffmpeg, "-y", "-i", str(input_path),
        "-filter_complex", fc,
        "-map", "[vout]", "-map", "[aout]",
        "-c:v", "libx264", "-crf", "18", "-preset", "fast", "-pix_fmt", "yuv420p", "-g", str(fps),
        "-c:a", "aac", "-b:a", "192k", "-ac", "2", "-ar", "48000",
        str(out_path),
    ]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    new_dur = float(probe_media(out_path)["duration"])
    print(f"[smart_cut] Kept {len(spans)} speech spans -> {new_dur:.2f}s ({out_path})")
    return new_dur


def main() -> int:
    ap = argparse.ArgumentParser(description="Remove silent pauses using FFmpeg silencedetect.")
    ap.add_argument("input", help="Input video file")
    ap.add_argument("--out", required=True, help="Output trimmed MP4 path")
    ap.add_argument("--noise-db", type=float, default=-32.0, help="Silence threshold in dB (default -32)")
    ap.add_argument("--min-silence", type=float, default=0.35, help="Minimum silence duration to cut in seconds")
    ap.add_argument("--margin", type=float, default=0.10, help="Natural breathing margin in seconds")
    ap.add_argument("--head-pad", type=float, default=0.30, help="Extra breathing room kept at video start (default 0.30s)")
    ap.add_argument("--tail-pad", type=float, default=0.60, help="Extra breathing room kept at video end (default 0.60s)")
    ap.add_argument("--trim-start", type=float, default=0.0, help="Optional start trim in seconds")
    ap.add_argument("--trim-end", type=float, default=None, help="Optional end trim in seconds")
    args = ap.parse_args()

    smart_cut(
        Path(args.input),
        Path(args.out),
        noise_db=args.noise_db,
        min_silence=args.min_silence,
        margin=args.margin,
        head_pad=args.head_pad,
        tail_pad=args.tail_pad,
        trim_start=args.trim_start,
        trim_end=args.trim_end,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
