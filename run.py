#!/usr/bin/env python3
"""Interactive CLI for video2shortkit (works completely without an AI assistant).

Guides the user through:
1. Silence trimming + local faster-whisper transcription
2. Storyboard & concept cards review (approve or edit JSON)
3. Background music choice (pure-Python synth_score.py)
4. Sound effects choice (pure-Python sfx_synth.py)
5. Publish mode (public safe-zone vs private large-card framing)
6. 4-frame visual preview check -> Final 1080x1920 MP4 + SRT render
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "scripts"))

from plan_builder import build_plan
from render_short import render_short
from smart_cut import smart_cut
from transcribe import transcribe_video


def ask_yes_no(prompt: str, default: bool = True) -> bool:
    hint = "Y/n" if default else "y/N"
    ans = input(f"{prompt} [{hint}]: ").strip().lower()
    if not ans:
        return default
    return ans in ("y", "yes", "1", "true", "是", "要")


def main() -> int:
    ap = argparse.ArgumentParser(description="Turn a talking-head video into a styled 9:16 mobile short.")
    ap.add_argument("input", help="Path to source video file (.mp4 / .mov)")
    ap.add_argument("--name", default=None, help="Output project name (default: input file stem)")
    ap.add_argument("--model", default="small", help="faster-whisper model (tiny/base/small/medium/large-v3-turbo)")
    ap.add_argument("--renderer", choices=["auto", "playwright", "pillow"], default="auto")
    ap.add_argument("--non-interactive", action="store_true", help="Skip prompts and use plan defaults")
    args = ap.parse_args()

    src = Path(args.input).expanduser().resolve()
    if not src.exists():
        print(f"[error] Input file not found: {src}")
        return 1

    proj_name = args.name or src.stem
    work_dir = ROOT / "work" / proj_name
    out_dir = ROOT / "output" / proj_name
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Step 1: Trim silent pauses
    cut_mp4 = work_dir / "cut.mp4"
    print("\n=== Step 1/5: Removing silent pauses (FFmpeg silencedetect) ===")
    dur = smart_cut(src, cut_mp4)
    print(f"Trimmed video duration: {dur:.2f}s")

    # Step 2: Offline transcription with faster-whisper
    tr_json = work_dir / "transcript.json"
    tr_srt = work_dir / "transcript_raw.srt"
    print(f"\n=== Step 2/5: Transcribing offline (faster-whisper '{args.model}') ===")
    transcribe_video(cut_mp4, tr_json, tr_srt, model_size=args.model)

    # Step 3: Build initial storyboard plan
    plan_path = work_dir / "storyboard_plan.json"
    plan = build_plan(tr_json, plan_path)

    if not args.non_interactive:
        print("\n=== Step 3/5: Storyboard & Concept Cards Check ===")
        print(f"Generated {len(plan['cards'])} concept cards and {len(plan['beats'])} caption beats ({dur:.1f}s):")
        for c in plan["cards"]:
            print(f"  - [{c['start']:5.1f}s - {c['end']:5.1f}s] {c['tag']}: {c['title']}")
        print(f"\nPlan file: {plan_path}")
        if not ask_yes_no("Is this storyboard & card structure OK as-is? (Choose 'n' to edit JSON first)", default=True):
            input(f"Edit {plan_path} now, then press Enter to reload...")
            plan = json.loads(plan_path.read_text(encoding="utf-8"))

        print("\n=== Step 4/5: Audio & Layout Preferences ===")
        want_bgm = ask_yes_no("Add pure-Python synthesized background music (auto-ducked under speech)?", default=True)
        plan["bgm"]["enabled"] = want_bgm
        if want_bgm:
            print("  Mood options: 1) playful (default)  2) warm  3) bright  4) calm")
            m_ans = input("  Choose mood [1-4, default 1]: ").strip()
            mood_map = {"1": "playful", "2": "warm", "3": "bright", "4": "calm"}
            plan["bgm"]["mood"] = mood_map.get(m_ans, "playful")

        want_sfx = ask_yes_no("Add pure-Python synthesized UI sound effects (chime/pop/blip)?", default=True)
        plan["sfx"]["enabled"] = want_sfx
        if want_sfx:
            loud_ans = input("  SFX volume: 1) Clear (-16 LUFS, default)  2) Soft (-20 LUFS): ").strip()
            plan["sfx"]["target_lufs"] = -20.0 if loud_ans == "2" else -16.0

        is_pub = ask_yes_no("Will you publish to TikTok/Reels/Shorts (strict safe-zone margins)?", default=False)
        plan["publish_mode"] = "public" if is_pub else "private"
        plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        # Preview gate
        preview_png = work_dir / "preview_sheet.png"
        render_short(cut_mp4, plan_path, out_dir / f"{proj_name}.mp4",
                     renderer=args.renderer, preview_only=True, preview_out=preview_png)
        print(f"\nPreview saved: {preview_png}")
        print("Check: make sure neither the top card nor the bottom captions cover the speaker's face or head.")
        print("       (If needed, adjust layout.card_top / layout.caption_y in storyboard_plan.json.)")
        if not ask_yes_no("Preview looks good (no face blocked)? Proceed to render final 1080x1920 MP4?", default=True):
            print(f"Stopped before final render. Edit {plan_path} and re-run render_short.py when ready.")
            return 0

    print("\n=== Step 5/5: Rendering Final 1080x1920 MP4 + SRT ===")
    final_mp4 = out_dir / f"{proj_name}.mp4"
    render_short(cut_mp4, plan_path, final_mp4, renderer=args.renderer)
    print(f"\nAll done! Final output:\n  Video: {final_mp4}\n  SRT:   {final_mp4.with_suffix('.srt')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
