#!/usr/bin/env python3
"""Cross-platform FFmpeg resolver and media probing utilities.

Works on Linux sandboxes (e.g. Meta Muse), macOS, and Windows without sudo:
prefers system ffmpeg, and automatically falls back to imageio-ffmpeg's bundled binary.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Dict, Optional


def get_ffmpeg() -> str:
    sys_bin = shutil.which("ffmpeg")
    if sys_bin:
        return sys_bin
    try:
        import imageio_ffmpeg  # type: ignore
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:
        raise RuntimeError(
            "FFmpeg not found. Install system ffmpeg or run `pip install imageio-ffmpeg`."
        ) from exc


def get_ffprobe() -> Optional[str]:
    return shutil.which("ffprobe")


def probe_media(path: str | Path) -> Dict[str, object]:
    """Return duration (float), width (int), height (int), fps (float), has_audio (bool)."""
    p = str(path)
    ffprobe = get_ffprobe()
    if ffprobe:
        r = subprocess.run(
            [
                ffprobe, "-v", "error",
                "-show_entries", "format=duration:stream=codec_type,width,height,r_frame_rate",
                "-of", "default=noprint_wrappers=1", p,
            ],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True,
        )
        duration = 0.0
        width, height = 0, 0
        fps = 30.0
        has_audio = False
        cur_type = ""
        for line in r.stdout.splitlines():
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip()
            if k == "codec_type":
                cur_type = v
                if v == "audio":
                    has_audio = True
            elif k == "duration" and v != "N/A":
                try:
                    duration = float(v)
                except ValueError:
                    pass
            elif cur_type == "video":
                if k == "width" and v.isdigit():
                    width = int(v)
                elif k == "height" and v.isdigit():
                    height = int(v)
                elif k == "r_frame_rate" and "/" in v:
                    num, den = v.split("/", 1)
                    if den.isdigit() and int(den) > 0:
                        fps = float(num) / float(den)
        return {"duration": duration, "width": width, "height": height, "fps": fps, "has_audio": has_audio}

    # Fallback: parse `ffmpeg -i` stderr when ffprobe is unavailable (e.g. imageio-ffmpeg only)
    ffmpeg = get_ffmpeg()
    r = subprocess.run([ffmpeg, "-i", p], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    text = r.stderr
    duration = 0.0
    m_dur = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if m_dur:
        duration = int(m_dur.group(1)) * 3600 + int(m_dur.group(2)) * 60 + float(m_dur.group(3))
    width, height = 0, 0
    m_wh = re.search(r"Video:.*?,\s*(\d{2,5})x(\d{2,5})", text)
    if m_wh:
        width, height = int(m_wh.group(1)), int(m_wh.group(2))
    fps = 30.0
    m_fps = re.search(r"(\d+(?:\.\d+)?)\s*fps", text)
    if m_fps:
        fps = float(m_fps.group(1))
    has_audio = "Audio:" in text
    return {"duration": duration, "width": width, "height": height, "fps": fps, "has_audio": has_audio}


def count_video_frames(path: str | Path) -> int:
    """Count the frames stored in the first video stream (works without ffprobe)."""
    r = subprocess.run(
        [get_ffmpeg(), "-nostdin", "-i", str(path), "-map", "0:v:0", "-c", "copy", "-f", "null", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace",
    )
    found = re.findall(r"frame=\s*(\d+)", r.stderr)
    if r.returncode != 0 or not found:
        raise RuntimeError(f"Cannot count the frames of {path}")
    return int(found[-1])


def measure_lufs(path: str | Path) -> Dict[str, float]:
    """Measure integrated LUFS and true peak dBFS using ffmpeg ebur128."""
    ffmpeg = get_ffmpeg()
    r = subprocess.run(
        [ffmpeg, "-i", str(path), "-af", "ebur128=peak=true:framelog=quiet", "-f", "null", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    i_vals = re.findall(r"I:\s*([-\d.]+)\s*LUFS", r.stderr)
    p_vals = re.findall(r"Peak:\s*([-\d.]+)\s*dBFS", r.stderr)
    return {
        "lufs": float(i_vals[-1]) if i_vals else -14.0,
        "true_peak": float(p_vals[-1]) if p_vals else -2.0,
    }
