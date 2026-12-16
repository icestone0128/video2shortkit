#!/usr/bin/env python3
"""Generate an editable storyboard_plan.json from a word-level transcript JSON.

Splits speech into crisp 5-8 character vertical caption beats, alternates near/closeup
camera shots, and drafts concept cards for each segment so either a human or an AI
can refine the copy before rendering.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import List


def split_beats(words: list, max_chars: int = 8) -> List[dict]:
    beats = []
    if not words:
        return beats

    buf_text = ""
    buf_start = None
    buf_end = 0.0
    beat_id = 1

    def flush():
        nonlocal buf_text, buf_start, buf_end, beat_id
        txt = buf_text.strip()
        if txt and buf_start is not None:
            beats.append({
                "id": beat_id,
                "start": round(buf_start, 3),
                "end": round(max(buf_end, buf_start + 0.3), 3),
                "text": txt,
                "emphasis": False,
                "highlight": "",
            })
            beat_id += 1
        buf_text = ""
        buf_start = None

    for w in words:
        wt = str(w.get("word", "")).strip()
        if not wt:
            continue
        ws = float(w.get("start", 0.0))
        we = float(w.get("end", ws + 0.2))
        if buf_start is None:
            buf_start = ws
        gap = ws - buf_end if buf_text else 0.0
        if buf_text and (len(buf_text) + len(wt) > max_chars or gap > 0.45):
            flush()
            buf_start = ws
        buf_text += wt
        buf_end = we
        if any(p in wt for p in "。！？?!，,"):
            buf_text = buf_text.rstrip("，,。")
            flush()

    flush()
    # Snap beat 0 to 0.000 so frame 0 has an active caption
    if beats:
        beats[0]["start"] = 0.0
        for i in range(len(beats) - 1):
            if beats[i + 1]["start"] - beats[i]["end"] < 0.25:
                beats[i]["end"] = beats[i + 1]["start"]
    return beats


def build_plan(transcript_json: Path, out_plan: Path, card_count: int = 6) -> dict:
    data = json.loads(transcript_json.read_text(encoding="utf-8"))
    words = data.get("words") or []
    dur = float(data.get("duration") or (words[-1]["end"] if words else 30.0))

    beats = split_beats(words, max_chars=8)
    # Mark every ~5th beat as an emphasis beat by default
    for i, b in enumerate(beats):
        if i > 0 and i % 5 == 4 and len(b["text"]) <= 7:
            b["emphasis"] = True

    # Build alternating near (1.0x) and closeup (1.24x) shot segments every ~6-8s
    n_cards = max(2, min(card_count, max(2, int(round(dur / 7.5)))))
    step = dur / n_cards
    shots = []
    cards = []
    icons = ["question", "bubble", "layers", "checklist", "network", "alert", "spark", "summary"]
    tones = ["brand", "rouge", "brand", "sprout", "brand", "rouge", "brand", "brand"]

    for i in range(n_cards):
        s = round(i * step, 3)
        e = round((i + 1) * step, 3) if i < n_cards - 1 else round(dur + 0.2, 3)
        shots.append({"start": s, "end": e, "closeup": (i % 2 == 1)})
        seg_beats = [b["text"] for b in beats if b["start"] >= s and b["start"] < e]
        snippet = "".join(seg_beats[:2])[:14] or f"重點 {i + 1}"
        cards.append({
            "id": i + 1,
            "start": s,
            "end": e,
            "tag": f"重點 {i + 1:02d}",
            "step_label": f"{i + 1:02d} / {n_cards:02d}",
            "icon": icons[i % len(icons)],
            "tone": tones[i % len(tones)],
            "title": snippet,
            "subtitle": "".join(seg_beats[2:4])[:20],
            "chips": [],
        })

    plan = {
        "title": "手機短片專案",
        "duration": round(dur, 3),
        "publish_mode": "private",
        "bgm": {"enabled": True, "mood": "playful", "bpm": 105},
        "sfx": {"enabled": True, "target_lufs": -16.0},
        "shots": shots,
        "cards": cards,
        "beats": beats,
    }
    out_plan.parent.mkdir(parents=True, exist_ok=True)
    out_plan.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[plan] Generated {out_plan}: {len(cards)} cards, {len(beats)} beats, {dur:.2f}s")
    return plan


def main() -> int:
    ap = argparse.ArgumentParser(description="Build editable storyboard_plan.json from transcript JSON.")
    ap.add_argument("transcript_json", help="Input transcript JSON from transcribe.py")
    ap.add_argument("--out", required=True, help="Output storyboard_plan.json path")
    ap.add_argument("--cards", type=int, default=6, help="Target number of concept cards (default 6)")
    args = ap.parse_args()
    build_plan(Path(args.transcript_json), Path(args.out), card_count=args.cards)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
