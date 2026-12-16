#!/usr/bin/env python3
"""Simple local offline transcription using faster-whisper (CPU int8 by default).

Outputs word-level JSON and SRT with optional Simplified -> Traditional Chinese conversion.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def fmt_srt_time(sec: float) -> str:
    ms = max(0, int(round(sec * 1000)))
    h = ms // 3600000
    ms %= 3600000
    m = ms // 60000
    ms %= 60000
    s = ms // 1000
    ms %= 1000
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def maybe_to_traditional(text: str, enabled: bool) -> str:
    if not enabled:
        return text
    try:
        from opencc import OpenCC  # type: ignore
        return OpenCC("s2twp").convert(text)
    except Exception:
        return text


def transcribe_video(
    input_path: Path,
    out_json: Path,
    out_srt: Path,
    model_size: str = "small",
    language: str = "zh",
    traditional: bool = True,
    device: str = "cpu",
    compute_type: str = "int8",
) -> dict:
    from faster_whisper import WhisperModel  # type: ignore

    print(f"[transcribe] Loading faster-whisper model '{model_size}' ({device}/{compute_type})...")
    model = WhisperModel(model_size, device=device, compute_type=compute_type)
    lang_arg = None if language == "auto" else language
    segments_gen, info = model.transcribe(
        str(input_path),
        language=lang_arg,
        word_timestamps=True,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 300},
    )

    words = []
    segments = []
    srt_lines = []
    idx = 1
    for seg in segments_gen:
        seg_text = maybe_to_traditional(seg.text.strip(), traditional)
        if not seg_text:
            continue
        segments.append({"start": round(seg.start, 3), "end": round(seg.end, 3), "text": seg_text})
        srt_lines.append(f"{idx}\n{fmt_srt_time(seg.start)} --> {fmt_srt_time(seg.end)}\n{seg_text}\n")
        idx += 1
        if seg.words:
            for w in seg.words:
                wt = maybe_to_traditional(w.word.strip(), traditional)
                if wt:
                    words.append({"start": round(w.start, 3), "end": round(w.end, 3), "word": wt})

    payload = {
        "engine": "faster-whisper",
        "model": model_size,
        "language": getattr(info, "language", language),
        "duration": round(getattr(info, "duration", 0.0), 3),
        "segments": segments,
        "words": words,
    }
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_srt.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    out_srt.write_text("\n".join(srt_lines), encoding="utf-8")
    print(f"[transcribe] Done: {len(segments)} segments, {len(words)} words -> {out_srt}")
    return payload


def main() -> int:
    ap = argparse.ArgumentParser(description="Offline transcription with faster-whisper.")
    ap.add_argument("input", help="Input video or audio file")
    ap.add_argument("--out-json", required=True, help="Output word-level JSON path")
    ap.add_argument("--out-srt", required=True, help="Output SRT path")
    ap.add_argument("--model", default="small", help="faster-whisper model size (tiny/base/small/medium/large-v3-turbo)")
    ap.add_argument("--language", default="zh", help="Language code or 'auto'")
    ap.add_argument("--no-traditional", action="store_true", help="Disable Simplified-to-Traditional Chinese conversion")
    ap.add_argument("--device", default="cpu", help="Device (cpu/cuda/auto)")
    ap.add_argument("--compute-type", default="int8", help="Compute type (int8/float16/float32)")
    args = ap.parse_args()

    transcribe_video(
        Path(args.input),
        Path(args.out_json),
        Path(args.out_srt),
        model_size=args.model,
        language=args.language,
        traditional=not args.no_traditional,
        device=args.device,
        compute_type=args.compute_type,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
