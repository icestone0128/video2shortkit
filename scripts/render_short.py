#!/usr/bin/env python3
"""Main cross-platform renderer for video2shortkit.

Supports:
- 9:16 1080x1920 scaling with alternating near (1.0x) and closeup (1.24x) jump cuts
- Dynamic concept cards + styled captions via Playwright (HTML/SVG) with automatic
  pure-Python Pillow fallback for restricted Linux sandboxes (e.g. Meta Muse)
- Pure-Python synthesized BGM (synth_score.py) with automatic speech ducking
- Pure-Python synthesized SFX cues (sfx_synth.py) synced to card transitions
- Two-pass loudnorm (-14 LUFS, TP <= -1.5 dBFS) + H.264 yuv420p + stereo AAC + aligned SRT
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List, Tuple

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from ffmpeg_utils import count_video_frames, get_ffmpeg, measure_lufs, probe_media
from fetch_font import ensure_font

FPS = 30
W, H = 1080, 1920


def run_cmd(cmd: list[str], capture: bool = False):
    if capture:
        return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True)
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)


def save_overlay_png(shot: bytes, dst: Path) -> None:
    """Save a browser screenshot as RGBA, whatever Chromium chose.

    Chromium writes a fully opaque frame as RGB and every other frame as RGBA. FFmpeg rebuilds
    its filter graph when the pixel format changes inside a PNG sequence and loses the frames
    in flight, so the short stutters each time a full-screen cutaway finishes fading in.
    """
    img = Image.open(io.BytesIO(shot))
    if img.mode == "RGBA":
        dst.write_bytes(shot)
    else:
        img.convert("RGBA").save(dst)


def require_all_frames(mp4: Path, dur: float) -> int:
    """Stop when the finished MP4 holds fewer frames than its length needs."""
    want = int(round(dur * FPS))
    got = count_video_frames(mp4)
    if got < want - 1:
        raise SystemExit(
            f"[error] {mp4} has {got} frames but {dur:.2f}s at {FPS} fps needs {want}: "
            f"{want - got} frames are missing and the picture will stutter. Do not deliver this file."
        )
    return got


def write_srt(beats: list, out_srt: Path) -> None:
    def fmt(sec: float) -> str:
        ms = max(0, int(round(sec * 1000)))
        h = ms // 3600000; ms %= 3600000
        m = ms // 60000; ms %= 60000
        s = ms // 1000; ms %= 1000
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    lines = []
    for i, b in enumerate(beats, 1):
        lines.append(f"{i}\n{fmt(b['start'])} --> {fmt(b['end'])}\n{b['text']}\n")
    out_srt.parent.mkdir(parents=True, exist_ok=True)
    out_srt.write_text("\n".join(lines), encoding="utf-8")


def launch_chromium(playwright):
    exe = os.environ.get("VIDEO2SHORT_CHROMIUM")
    if exe:
        return playwright.chromium.launch(executable_path=exe)
    return playwright.chromium.launch()


def has_playwright_chromium() -> bool:
    try:
        from playwright.sync_api import sync_playwright  # type: ignore
        with sync_playwright() as p:
            b = launch_chromium(p)
            b.close()
        return True
    except Exception:
        return False


def _find_mediapipe_python() -> str | None:
    """Locate a Python interpreter that has mediapipe + cv2 installed for borderless person cutout."""
    candidates = [sys.executable]
    home = Path.home()
    for pat in (
        home / ".local/share/agent-tools/project-runtimes",
        home / ".codex/python-tools",
    ):
        if pat.exists():
            for p in sorted(pat.glob("*/.venv/bin/python")):
                candidates.append(str(p))
    for py in candidates:
        if not Path(py).exists():
            continue
        try:
            r = subprocess.run([py, "-c", "import mediapipe, cv2"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if r.returncode == 0:
                return py
        except Exception:
            pass
    return None


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def _ease_out_cubic(x: float) -> float:
    c = _clamp01(x)
    return 1.0 - (1.0 - c) ** 3


def _draw_cutaway_pillow(draw: ImageDraw.ImageDraw, cut: dict, dt: float, font_path: Path) -> None:
    """Pure-Python Pillow full-screen programmed animation cutaway (flow / compare / mindmap / bars)."""
    dark = cut.get("theme") == "roast"
    bg = (51, 37, 29, 255) if dark else (247, 245, 241, 255)
    card_bg = (62, 46, 36, 255) if dark else (255, 255, 255, 255)
    border = (92, 71, 59, 255) if dark else (229, 225, 217, 255)
    ink = (247, 245, 241, 255) if dark else (43, 36, 32, 255)
    tea = (213, 200, 188, 255) if dark else (107, 95, 85, 255)
    kicker_bg = (90, 66, 32, 255) if dark else (255, 235, 223, 255)
    kicker_fg = (249, 196, 66, 255) if dark else (142, 66, 11, 255)
    cat_colors = [(0, 132, 126), (35, 88, 138), (120, 96, 160), (123, 64, 107)]

    draw.rectangle([0, 0, W, H], fill=bg)
    draw.rectangle([0, 0, W, 14], fill=(183, 89, 27, 255))

    f_kicker = ImageFont.truetype(str(font_path), 30)
    f_h1 = ImageFont.truetype(str(font_path), 64)
    f_sub = ImageFont.truetype(str(font_path), 34)
    f_item = ImageFont.truetype(str(font_path), 40)
    f_desc = ImageFont.truetype(str(font_path), 30)
    f_num = ImageFont.truetype(str(font_path), 34)

    p_hdr = _ease_out_cubic(dt / 0.35)
    dy = int((1.0 - p_hdr) * 28)
    kicker = str(cut.get("kicker") or "程式動畫圖解")
    draw.rounded_rectangle([86, 210 + dy, 406, 268 + dy], radius=28, fill=kicker_bg)
    kb = draw.textbbox((0, 0), kicker, font=f_kicker)
    draw.text((246 - (kb[2] - kb[0]) // 2, 220 + dy), kicker, fill=kicker_fg, font=f_kicker)
    draw.text((86, 286 + dy), str(cut.get("title") or ""), fill=ink, font=f_h1)
    draw.rounded_rectangle([86, 378 + dy, 306, 388 + dy], radius=5, fill=(249, 196, 66, 255))
    if cut.get("subtitle"):
        draw.text((86, 408 + dy), str(cut["subtitle"]), fill=tea, font=f_sub)

    anim = cut.get("anim") or "flow"
    items = cut.get("items") or []

    if anim == "compare":
        left = items[0] if len(items) > 0 else {"label": "常見誤區", "desc": "沒有焦點地發問"}
        right = items[1] if len(items) > 1 else {"label": "正確做法", "desc": "先鎖定核心問題意識"}
        p_l = _ease_out_cubic((dt - 0.15) / 0.45)
        p_r = _ease_out_cubic((dt - 0.55) / 0.48)
        if p_l > 0.05:
            ly = 560 + int((1.0 - p_l) * 40)
            draw.rounded_rectangle([86, ly, 994, ly + 250], radius=26,
                                   fill=(74, 42, 45, 255) if dark else (255, 234, 235, 255),
                                   outline=(159, 62, 75, 255), width=4)
            draw.ellipse([132, ly + 81, 220, ly + 169], fill=(159, 62, 75, 255))
            draw.text((160, ly + 100), "X", fill=(255, 255, 255, 255), font=f_item)
            draw.text((252, ly + 62), str(left.get("label", "")), fill=(146, 57, 69, 255) if not dark else (255, 184, 190, 255), font=f_item)
            draw.text((252, ly + 132), str(left.get("desc", "")), fill=ink, font=f_desc)
        if p_r > 0.05:
            ry = 890 + int((1.0 - p_r) * 40)
            draw.rounded_rectangle([86, ry, 994, ry + 270], radius=26,
                                   fill=(38, 59, 30, 255) if dark else (232, 245, 225, 255),
                                   outline=(75, 131, 35, 255), width=5)
            draw.ellipse([130, ry + 89, 222, ry + 181], fill=(75, 131, 35, 255))
            draw.text((158, ry + 110), "OK", fill=(255, 255, 255, 255), font=f_num)
            draw.text((252, ry + 66), str(right.get("label", "")), fill=(59, 105, 25, 255) if not dark else (181, 232, 155, 255), font=f_item)
            draw.text((252, ry + 140), str(right.get("desc", "")), fill=ink, font=f_desc)
    elif anim == "mindmap":
        cx, cy = 540, 835
        targets = [(250, 615), (830, 615), (250, 1055), (830, 1055)]
        for idx, b in enumerate(items[:4]):
            tx, ty = targets[idx]
            p_l = _ease_out_cubic((dt - (0.32 + idx * 0.18)) / 0.36)
            p_n = _ease_out_cubic((dt - (0.48 + idx * 0.18)) / 0.34)
            col = cat_colors[idx % len(cat_colors)] + (255,)
            if p_l > 0.05:
                ex = int(cx + (tx - cx) * p_l)
                ey = int(cy + (ty - cy) * p_l)
                draw.line([cx, cy, ex, ey], fill=col, width=8)
            if p_n > 0.05:
                draw.rounded_rectangle([tx - 180, ty - 76, tx + 180, ty + 76], radius=22, fill=card_bg, outline=col, width=5)
                draw.text((tx - 150, ty - 42), str(b.get("label", "")), fill=ink, font=f_num)
                draw.text((tx - 150, ty + 10), str(b.get("desc", "")), fill=tea, font=f_desc)
        hub = str(cut.get("hub") or (items[0].get("label") if items else "核心"))
        draw.ellipse([cx - 118, cy - 118, cx + 118, cy + 118], fill=(183, 89, 27, 255), outline=(249, 196, 66, 255), width=8)
        hb = draw.textbbox((0, 0), hub, font=f_item)
        draw.text((cx - (hb[2] - hb[0]) // 2, cy - 24), hub, fill=(255, 255, 255, 255), font=f_item)
    elif anim == "bars":
        lst = items[:4]
        max_v = max([1.0] + [float(it.get("value", 100)) for it in lst])
        for idx, it in enumerate(lst):
            y = 570 + idx * 158
            p = _ease_out_cubic((dt - (0.18 + idx * 0.16)) / 0.52)
            val = float(it.get("value", 80))
            is_top = val == max_v
            col = (183, 89, 27, 255) if is_top else cat_colors[idx % len(cat_colors)] + (255,)
            draw.text((96, y - 36), str(it.get("label", "")), fill=ink, font=f_num)
            pct_col = (249, 196, 66, 255) if (dark and is_top) else (ink if dark else col)
            draw.text((860, y - 36), f"{int(round(val * p))}{it.get('unit', '%')}", fill=pct_col, font=f_num)
            draw.rounded_rectangle([96, y + 16, 984, y + 60], radius=22, fill=border)
            bw = max(24, int((val / max_v) * 690 * p))
            draw.rounded_rectangle([96, y + 16, 96 + bw, y + 60], radius=22, fill=col)
    else:
        # flow
        lst = items[:4]
        step_h = 172 if len(lst) <= 3 else 140
        gap = 52 if len(lst) <= 3 else 34
        for idx, it in enumerate(lst):
            y = 550 + idx * (step_h + gap)
            p_b = _ease_out_cubic((dt - (0.12 + idx * 0.24)) / 0.42)
            if p_b < 0.05:
                continue
            is_last = idx == len(lst) - 1
            col = (183, 89, 27, 255) if is_last else cat_colors[idx % len(cat_colors)] + (255,)
            bfill = ((84, 44, 18, 255) if dark else (255, 235, 223, 255)) if is_last else card_bg
            yy = y + int((1.0 - p_b) * 24)
            draw.rounded_rectangle([86, yy, 994, yy + step_h], radius=24, fill=bfill, outline=col, width=5 if is_last else 3)
            cy = yy + step_h // 2
            draw.ellipse([126, cy - 38, 202, cy + 38], fill=col)
            draw.text((146, cy - 20), f"0{idx + 1}", fill=(255, 255, 255, 255), font=f_num)
            draw.text((232, cy - 42), str(it.get("label", "")), fill=ink, font=f_item)
            draw.text((232, cy + 12), str(it.get("desc", "")), fill=tea, font=f_desc)
            if not is_last:
                p_a = _ease_out_cubic((dt - (0.30 + idx * 0.24)) / 0.28)
                if p_a > 0.05:
                    ay1 = yy + step_h + 6
                    ay2 = ay1 + int((gap - 14) * p_a)
                    draw.line([540, ay1, 540, ay2], fill=(183, 89, 27, 255), width=7)


def render_frame_pillow(t: float, plan: dict, font_path: Path) -> Image.Image:
    """Pure-Python Pillow transparent overlay renderer (zero browser dependencies)."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    is_public = plan.get("publish_mode") == "public"
    layout = plan.get("layout") or {}

    f_tag = ImageFont.truetype(str(font_path), 28)
    f_title = ImageFont.truetype(str(font_path), 48)
    f_sub = ImageFont.truetype(str(font_path), 30)
    f_cap = ImageFont.truetype(str(font_path), 64)
    f_cap_em = ImageFont.truetype(str(font_path), 70)

    # 0. Full-screen programmed animation cutaway (B-roll)
    active_cut = None
    for cw in plan.get("cutaways") or []:
        if cw["start"] <= t < cw["end"]:
            active_cut = cw
            break
    if active_cut:
        _draw_cutaway_pillow(draw, active_cut, t - float(active_cut["start"]), font_path)

    # 1. Active concept card (hidden during full-screen cutaway)
    active_card = None
    if not active_cut:
        for c in plan.get("cards") or []:
            if c["start"] <= t < c["end"]:
                active_card = c
                break
    if active_card:
        default_top = 288 if is_public else 108
        top_y = int(layout.get("card_top", default_top))
        left_x = 110 if is_public else 80
        card_w = 780 if is_public else 920
        card_h = 252
        tone = active_card.get("tone", "brand")
        accent_rgb = (159, 62, 75) if tone == "rouge" else ((75, 131, 35) if tone == "sprout" else (183, 89, 27))
        # Card background + top accent bar
        draw.rounded_rectangle([left_x, top_y, left_x + card_w, top_y + card_h], radius=20,
                               fill=(247, 245, 241, 248), outline=(229, 225, 217, 255), width=2)
        draw.rounded_rectangle([left_x, top_y, left_x + card_w, top_y + 12], radius=4, fill=accent_rgb + (255,))
        # Tag pill
        tag_txt = str(active_card.get("tag", "重點"))
        tb = draw.textbbox((0, 0), tag_txt, font=f_tag)
        pw = (tb[2] - tb[0]) + 34
        draw.rounded_rectangle([left_x + 32, top_y + 28, left_x + 32 + pw, top_y + 70], radius=18, fill=accent_rgb + (255,))
        draw.text((left_x + 49, top_y + 32), tag_txt, fill=(255, 255, 255, 255), font=f_tag)
        # Step label
        step_txt = str(active_card.get("step_label", ""))
        if step_txt:
            sb = draw.textbbox((0, 0), step_txt, font=f_tag)
            draw.text((left_x + card_w - 32 - (sb[2] - sb[0]), top_y + 32), step_txt, fill=(107, 95, 85, 255), font=f_tag)
        # Title & subtitle
        draw.text((left_x + 32, top_y + 92), str(active_card.get("title", "")), fill=(43, 36, 32, 255), font=f_title)
        sub_txt = str(active_card.get("subtitle", ""))
        if sub_txt:
            draw.text((left_x + 32, top_y + 168), sub_txt, fill=(107, 95, 85, 255), font=f_sub)

    # 2. FX layer in Pillow (auto-fit cover title, auto-fit banners, stickers)
    banner_active = False
    cov = plan.get("cover_title") or {}
    if cov.get("text") and 0.0 <= t < float(cov.get("duration", 0.45)):
        cov_txt = str(cov["text"])
        cov_fs = min(82, int(820 / max(1, len(cov_txt))))
        f_cov = ImageFont.truetype(str(font_path), cov_fs)
        cov_y = int(cov.get("y", 418))
        cov_op = max(0.0, min(1.0, (float(cov.get("duration", 0.45)) - t) / 0.12))
        def _a(rgba):
            return rgba[:3] + (int(rgba[3] * cov_op),)
        draw.rounded_rectangle([64, cov_y, 1016, cov_y + 164], radius=28, fill=_a((51, 37, 29, 230)), outline=_a((249, 196, 66, 255)), width=5)
        cb = draw.textbbox((0, 0), cov_txt, font=f_cov)
        draw.text((540 - (cb[2] - cb[0]) // 2, cov_y + 82 - (cb[3] - cb[1]) // 2 - cb[1] // 2), cov_txt, fill=_a((249, 196, 66, 255)), font=f_cov)
        if cov.get("sub"):
            draw.rounded_rectangle([240, cov_y + 178, 840, cov_y + 234], radius=28, fill=_a((183, 89, 27, 255)))
            sb = draw.textbbox((0, 0), str(cov["sub"]), font=f_sub)
            draw.text((540 - (sb[2] - sb[0]) // 2, cov_y + 188), str(cov["sub"]), fill=_a((255, 255, 255, 255)), font=f_sub)

    for bn in plan.get("banners") or []:
        if float(bn["start"]) <= t < float(bn["end"]):
            banner_active = True
            bn_txt = str(bn.get("text", ""))
            bn_fs = min(80, int(840 / max(1, len(bn_txt))))
            f_bn = ImageFont.truetype(str(font_path), bn_fs)
            bn_y = int(bn.get("y", 840))
            draw.rectangle([0, bn_y, W, bn_y + 212], fill=(51, 37, 29, 235))
            draw.rectangle([0, bn_y, W, bn_y + 8], fill=(249, 196, 66, 255))
            draw.rectangle([0, bn_y + 204, W, bn_y + 212], fill=(183, 89, 27, 255))
            bb = draw.textbbox((0, 0), bn_txt, font=f_bn)
            draw.text((540 - (bb[2] - bb[0]) // 2, bn_y + 106 - (bb[3] - bb[1]) // 2 - bb[1] // 2), bn_txt, fill=(249, 196, 66, 255), font=f_bn)

    for st in plan.get("stickers") or []:
        if float(st["start"]) <= t < float(st["end"]):
            sx, sy = int(st.get("x", 820)), int(st.get("y", 1080))
            draw.rounded_rectangle([sx - 105, sy - 105, sx + 105, sy + 105], radius=34, fill=(255, 255, 255, 250), outline=(183, 89, 27, 255), width=6)
            draw.rounded_rectangle([sx - 90, sy + 44, sx + 90, sy + 88], radius=20, fill=(51, 37, 29, 255))
            lb = draw.textbbox((0, 0), str(st.get("label", "")), font=f_tag)
            draw.text((sx - (lb[2] - lb[0]) // 2, sy + 52), str(st.get("label", "")), fill=(249, 196, 66, 255), font=f_tag)

    # 3. Active caption beat (paused while a full-width kinetic banner is active)
    beats = plan.get("beats") or []
    active_beat = None
    if not banner_active:
        for b in beats:
            if b["start"] <= t < b["end"]:
                active_beat = b
                break
        if not active_beat and beats and t >= beats[-1]["end"]:
            active_beat = beats[-1]

    if active_beat:
        txt = str(active_beat["text"])
        em = bool(active_beat.get("emphasis"))
        font = f_cap_em if em else f_cap
        bb = draw.textbbox((0, 0), txt, font=font)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        cx = 450 if is_public else 540
        default_cy = 1160 if is_public else 1320
        cy = int(layout.get("caption_y", default_cy))
        pad_x, pad_y = 28, 18
        bx1, by1 = cx - tw // 2 - pad_x, cy - th // 2 - pad_y
        bx2, by2 = cx + tw // 2 + pad_x, cy + th // 2 + pad_y
        bg_rgba = (51, 37, 29, 235) if em else (51, 37, 29, 220)
        outline = (249, 196, 66, 150) if em else None
        draw.rounded_rectangle([bx1, by1, bx2, by2], radius=16, fill=bg_rgba, outline=outline, width=2 if em else 0)
        txt_color = (249, 196, 66, 255) if em else (255, 255, 255, 255)
        draw.text((cx - tw // 2, cy - th // 2 - bb[1] // 2), txt, fill=txt_color, font=font)

    return img


def build_base_video(input_mp4: Path, plan: dict, work_dir: Path) -> Tuple[Path, float]:
    """Scale input to 1080x1920 with alternating near/closeup jump cuts and normalized voice."""
    ffmpeg = get_ffmpeg()
    info = probe_media(input_mp4)
    dur = float(info["duration"])
    src_w, src_h = int(info["width"]) or 720, int(info["height"]) or 1280

    # Compute 9:16 base crop if source is landscape; otherwise keep full 9:16
    if src_w > src_h:
        crop_w = int(round(src_h * 9 / 16)) // 2 * 2
        crop_x = (src_w - crop_w) // 2
        base_filter = f"crop={crop_w}:{src_h}:{crop_x}:0"
        eff_w, eff_h = crop_w, src_h
    else:
        base_filter = "null"
        eff_w, eff_h = src_w, src_h

    # 1.24x closeup crop centered horizontally, slightly upper vertically to keep eyes in upper third
    zw = int(round(eff_w / 1.24)) // 2 * 2
    zh = int(round(eff_h / 1.24)) // 2 * 2
    zx = max(0, (eff_w - zw) // 2)
    zy = max(0, int((eff_h - zh) * 0.22))

    shots = plan.get("shots") or [{"start": 0.0, "end": dur + 0.1, "closeup": False}]
    global_blur_inset = plan.get("framing") == "blur_inset"
    any_blur_inset = global_blur_inset or any(bool(sh.get("blur_inset")) for sh in shots)

    mask_path = None
    iw = ih = ix = iy = 0
    if any_blur_inset:
        inset_scale = float(plan.get("inset_scale", 0.78))
        iw = int(round(W * inset_scale)) // 2 * 2
        ih = int(round(H * inset_scale)) // 2 * 2
        ix = (W - iw) // 2
        iy = int(plan.get("inset_y", max(180, (H - ih) // 2 + 50)))
        feather = 36
        mask_img = Image.new("L", (iw, ih), 0)
        md = ImageDraw.Draw(mask_img)
        md.rounded_rectangle([feather, feather, iw - feather, ih - feather], radius=36, fill=255)
        mask_img = mask_img.filter(ImageFilter.GaussianBlur(radius=feather * 0.55))
        mask_path = work_dir / "inset_mask.png"
        mask_img.save(mask_path)

    parts, v_labels = [], []
    for i, sh in enumerate(shots):
        s = float(sh["start"])
        e = min(float(sh["end"]), dur)
        if s >= dur - 0.02:
            break
        use_inset = bool(sh.get("blur_inset")) or (global_blur_inset and sh.get("blur_inset") is not False)
        if sh.get("closeup"):
            vf_core = (
                f"[0:v]trim=start={s:.3f}:end={e:.3f},setpts=PTS-STARTPTS,"
                f"{base_filter},crop={zw}:{zh}:{zx}:{zy},"
                f"scale={W}:{H}:flags=lanczos,setsar=1,unsharp=5:5:0.35:5:5:0.0,fps={FPS}"
            )
        else:
            vf_core = (
                f"[0:v]trim=start={s:.3f}:end={e:.3f},setpts=PTS-STARTPTS,"
                f"{base_filter},scale={W}:{H}:flags=lanczos,setsar=1,unsharp=5:5:0.3:5:5:0.0,fps={FPS}"
            )
        if use_inset:
            # Per-shot shrink + soft-feathered blurred-edge background (only when layout needs extra room)
            parts.append(
                f"{vf_core},split=2[vbg_r{i}][vfg_r{i}];"
                f"[vbg_r{i}]gblur=sigma=34,eq=brightness=-0.06:saturation=0.88[vbg{i}];"
                f"[vfg_r{i}]scale={iw}:{ih}:flags=lanczos,format=rgba[vfg_s{i}];"
                f"[1:v]format=gray[vmask{i}];"
                f"[vfg_s{i}][vmask{i}]alphamerge[vfg_soft{i}];"
                f"[vbg{i}][vfg_soft{i}]overlay={ix}:{iy}:format=auto:shortest=1[v{i}]"
            )
        else:
            parts.append(f"{vf_core}[v{i}]")
        v_labels.append(f"[v{i}]")
    parts.append(f"{''.join(v_labels)}concat=n={len(v_labels)}:v=1:a=0[vout]")

    base_mp4 = work_dir / "base_1080x1920.mp4"
    if any_blur_inset and mask_path is not None:
        run_cmd([
            ffmpeg, "-y", "-i", str(input_mp4), "-loop", "1", "-i", str(mask_path),
            "-filter_complex", ";".join(parts),
            "-map", "[vout]", "-map", "0:a:0",
            "-c:v", "libx264", "-crf", "17", "-preset", "fast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ac", "2", "-ar", "48000",
            "-shortest", str(base_mp4),
        ])
    else:
        run_cmd([
            ffmpeg, "-y", "-i", str(input_mp4),
            "-filter_complex", ";".join(parts),
            "-map", "[vout]", "-map", "0:a:0",
            "-c:v", "libx264", "-crf", "17", "-preset", "fast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ac", "2", "-ar", "48000",
            "-shortest", str(base_mp4),
        ])
    return base_mp4, float(probe_media(base_mp4)["duration"])


def build_audio_mix(base_mp4: Path, plan: dict, dur: float, work_dir: Path) -> Path:
    """Synthesize pure-Python BGM & SFX (when enabled), duck BGM under voice, normalize to -14 LUFS."""
    ffmpeg = get_ffmpeg()
    voice_wav = work_dir / "voice_raw.wav"
    voice_af_parts = []
    head_mute = float(plan.get("head_mute") or 0.0)
    tail_mute = float(plan.get("tail_mute") or 0.0)
    if head_mute > 0.01:
        # Silence stray vocal bleed in the opening lead-in + gentle 60ms fade-in (BGM still plays cleanly)
        voice_af_parts.append(f"volume=enable='between(t,0,{head_mute:.3f})':volume=0,afade=t=in:st={head_mute:.3f}:d=0.06")
    if tail_mute > 0.01 and dur > tail_mute + 0.1:
        ts = max(0.0, dur - tail_mute)
        voice_af_parts.append(f"afade=t=out:st={max(0.0, ts - 0.06):.3f}:d=0.06,volume=enable='between(t,{ts:.3f},{dur + 1.0:.3f})':volume=0")
    v_cmd = [ffmpeg, "-y", "-i", str(base_mp4), "-vn"]
    if voice_af_parts:
        v_cmd += ["-af", ",".join(voice_af_parts)]
    v_cmd += ["-ar", "48000", "-ac", "2", str(voice_wav)]
    run_cmd(v_cmd)
    voice_lufs = measure_lufs(voice_wav)["lufs"]

    current_mix = voice_wav

    # 1. Optional pure-Python BGM (synth_score.py) with automatic speech ducking
    bgm_cfg = plan.get("bgm") or {}
    if bgm_cfg.get("enabled"):
        mood = str(bgm_cfg.get("mood", "playful"))
        bpm = int(bgm_cfg.get("bpm", 105))
        bgm_raw = work_dir / "bgm_synth.wav"
        print(f"[audio] Synthesizing pure-Python BGM ({mood}, {bpm} BPM)...")
        run_cmd([
            sys.executable, str(ROOT / "scripts/audio/synth_score.py"),
            "--mood", mood, "--bpm", str(bpm), "--duration", f"{dur + 1.0:.2f}",
            "--out", str(bgm_raw),
        ])
        bgm_lufs = measure_lufs(bgm_raw)["lufs"]
        gain_db = (voice_lufs - 16.0) - bgm_lufs
        fade_st = max(0.0, dur - 1.0)
        bgm_ready = work_dir / "bgm_ready.wav"
        bgm_af = f"volume={gain_db:.2f}dB,bass=g=4:f=110,afade=t=out:st={fade_st:.3f}:d=1.0"
        bgm_drops = plan.get("bgm_drops") or []
        if bgm_drops:
            drop_expr = "+".join(f"between(t,{float(d['start']):.3f},{float(d['end']):.3f})" for d in bgm_drops)
            bgm_af += f",volume=enable='{drop_expr}':volume=0.04"
        run_cmd([
            ffmpeg, "-y", "-i", str(bgm_raw), "-t", f"{dur:.3f}",
            "-af", bgm_af,
            "-ar", "48000", "-ac", "2", str(bgm_ready),
        ])
        ducked_wav = work_dir / "voice_plus_bgm.wav"
        # Sidechain ducking: music ducks ~6 dB whenever voice is present
        run_cmd([
            ffmpeg, "-y", "-i", str(voice_wav), "-i", str(bgm_ready),
            "-filter_complex",
            "[0:a]asplit=2[v_main][v_sc];"
            "[1:a][v_sc]sidechaincompress=threshold=0.02:ratio=4:attack=30:release=350[bgm_d];"
            "[v_main][bgm_d]amix=inputs=2:duration=first:normalize=0[aout]",
            "-map", "[aout]", "-ar", "48000", "-ac", "2", str(ducked_wav),
        ])
        current_mix = ducked_wav

    # 2. Optional pure-Python SFX (sfx_synth.py) synced to card transitions & chip reveals
    sfx_cfg = plan.get("sfx") or {}
    if sfx_cfg.get("enabled"):
        target_lufs = float(sfx_cfg.get("target_lufs", -16.0))
        cues = []
        for idx, c in enumerate(plan.get("cards") or []):
            t = float(c["start"])
            if t > 0.2:
                snd = "chime" if idx % 2 == 0 else "pop"
                args = (
                    {"freqs": [1046.5, 1318.51, 1567.98], "dur": 0.55, "tau": 0.22}
                    if snd == "chime" else {"f0": 880, "f1": 1320}
                )
                cues.append({"t": round(max(0.05, t - 0.08), 3), "sound": snd, "gain": 0.9, "args": args})
            for ch in c.get("chips") or []:
                at = float(ch.get("at", 0))
                if at > t + 0.5:
                    cues.append({"t": round(at - 0.06, 3), "sound": "blip", "gain": 0.85,
                                 "args": {"freq": 1318.51, "dur": 0.20}})
        for cw in plan.get("cutaways") or []:
            ct = float(cw["start"])
            if ct > 0.15:
                cues.append({"t": round(max(0.05, ct - 0.06), 3), "sound": "chime", "gain": 0.95,
                             "args": {"freqs": [880.0, 1108.73, 1318.51], "dur": 0.50, "tau": 0.20}})
        for bn in plan.get("banners") or []:
            bt = float(bn["start"])
            cues.append({"t": round(max(0.02, bt - 0.04), 3), "sound": "whoosh", "gain": 0.85,
                         "args": {"dur": 0.32, "f0": 260, "f1": 1600}})
        for sl in plan.get("speedlines") or []:
            st = float(sl["start"])
            cues.append({"t": round(max(0.02, st), 3), "sound": "whoosh", "gain": 0.78,
                         "args": {"dur": 0.36, "f0": 320, "f1": 1900}})
        for sk in plan.get("stickers") or []:
            kt = float(sk["start"])
            cues.append({"t": round(max(0.04, kt - 0.03), 3), "sound": "pop", "gain": 0.92,
                         "args": {"f0": 920, "f1": 1460}})
        if cues:
            cue_file = work_dir / "sfx_cues.json"
            cue_file.write_text(
                json.dumps({"duration": round(dur, 3), "sample_rate": 48000, "target_lufs": target_lufs, "cues": cues},
                           ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            sfx_wav = work_dir / "sfx.wav"
            print(f"[audio] Synthesizing {len(cues)} pure-Python SFX cues ({target_lufs} LUFS)...")
            run_cmd([sys.executable, str(ROOT / "scripts/audio/sfx_synth.py"), "cues", str(cue_file), "--out", str(sfx_wav)])
            mixed_sfx = work_dir / "mix_with_sfx.wav"
            run_cmd([
                ffmpeg, "-y", "-i", str(current_mix), "-i", str(sfx_wav),
                "-filter_complex", "[0:a][1:a]amix=inputs=2:duration=first:normalize=0[aout]",
                "-map", "[aout]", "-ar", "48000", "-ac", "2", str(mixed_sfx),
            ])
            current_mix = mixed_sfx

    # 3. Two-pass loudnorm to -14 LUFS, TP=-2
    r = run_cmd([ffmpeg, "-y", "-i", str(current_mix), "-af", "loudnorm=I=-14:TP=-2:LRA=11:print_format=json", "-f", "null", "-"], capture=True)
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr, re.S)
    master_wav = work_dir / "master_audio.wav"
    if m:
        st = json.loads(m.group(0))
        af = (
            f"loudnorm=I=-14:TP=-2:LRA=11:linear=true"
            f":measured_I={st['input_i']}:measured_TP={st['input_tp']}"
            f":measured_LRA={st['input_lra']}:measured_thresh={st['input_thresh']}"
            f":offset={st['target_offset']}"
        )
        run_cmd([ffmpeg, "-y", "-i", str(current_mix), "-af", af, "-ar", "48000", "-ac", "2", str(master_wav)])
    else:
        shutil.copy2(current_mix, master_wav)
    return master_wav


def render_preview_sheet(base_mp4: Path, plan: dict, dur: float, out_png: Path, renderer: str, font_path: Path, input_mp4: Path | None = None) -> None:
    ffmpeg = get_ffmpeg()
    times = [0.0, dur * 0.28, dur * 0.60, max(0.0, dur - 0.5)]
    cutaways = plan.get("cutaways") or []
    if cutaways:
        cw = cutaways[0]
        times[2] = min(max(0.0, dur - 0.2), float(cw["start"]) + (float(cw["end"]) - float(cw["start"])) * 0.65)
    tiles = []
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)
        pw_ctx = None
        browser = page = None
        if renderer == "playwright":
            from playwright.sync_api import sync_playwright  # type: ignore
            pw_ctx = sync_playwright().start()
            browser = launch_chromium(pw_ctx)
            page = browser.new_page(viewport={"width": W, "height": H})
            page.goto((ROOT / "templates/overlay.html").as_uri())
            page.evaluate("() => document.fonts.ready")
            page.evaluate("(p) => window.setPlan(p)", plan)
        try:
            for i, t in enumerate(times, 1):
                bg_p = tdir / f"bg_{i}.png"
                run_cmd([ffmpeg, "-y", "-ss", f"{t:.2f}", "-i", str(base_mp4), "-frames:v", "1", str(bg_p)])
                bg = Image.open(bg_p).convert("RGBA")
                in_cut = any(cw["start"] <= t < cw["end"] and cw.get("pip", True) for cw in (plan.get("cutaways") or []))
                if renderer == "playwright" and page is not None:
                    ov_p = tdir / f"ov_{i}.png"
                    page.evaluate("(t) => window.draw(t)", t)
                    page.screenshot(path=str(ov_p), omit_background=True)
                    ov = Image.open(ov_p).convert("RGBA")
                else:
                    ov = render_frame_pillow(t, plan, font_path)
                comp_rgba = Image.alpha_composite(bg, ov)
                # Composite borderless cutout speaker ON TOP of cutaway animation (Style A/B PiP)
                if in_cut:
                    mp_py = _find_mediapipe_python()
                    if mp_py:
                        cut_p = tdir / f"cutout_{i}.png"
                        run_cmd([
                            mp_py, str(ROOT / "scripts/person_cutout.py"),
                            "--input", str(input_mp4 or base_mp4), "--intervals-json", "[]",
                            "--out-dir", str(cut_p), "--model-dir", str(ROOT / "assets/models"),
                            "--single-time", f"{t:.2f}", "--width", "400", "--height", "534",
                        ])
                        if cut_p.exists():
                            person = Image.open(cut_p).convert("RGBA")
                            comp_rgba.alpha_composite(person, (W - 400, H - 534))
                comp = comp_rgba.convert("RGB").resize((324, 576), Image.Resampling.LANCZOS)
                tiles.append((f"#{i} ({t:.1f}s)", comp))
        finally:
            if browser:
                browser.close()
            if pw_ctx:
                pw_ctx.stop()

    pad, hdr = 14, 38
    sheet = Image.new("RGB", (pad + len(tiles) * (324 + pad), pad + hdr + 576 + pad), (247, 245, 241))
    d = ImageDraw.Draw(sheet)
    f = ImageFont.truetype(str(font_path), 22)
    for idx, (label, tile) in enumerate(tiles):
        x = pad + idx * (324 + pad)
        d.text((x + 6, pad + 6), label, fill=(43, 36, 32), font=f)
        sheet.paste(tile, (x, pad + hdr))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_png)
    print(f"[preview] Saved 4-frame preview sheet -> {out_png}")


def render_overlay_sequence(total_frames: int, plan: dict, work_dir: Path, renderer: str, font_path: Path) -> Path:
    ov_dir = work_dir / "ov_frames"
    cache_dir = work_dir / "ov_cache"
    for d in (ov_dir, cache_dir):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True, exist_ok=True)

    unique = 0
    if renderer == "playwright":
        from playwright.sync_api import sync_playwright  # type: ignore
        with sync_playwright() as p:
            browser = launch_chromium(p)
            page = browser.new_page(viewport={"width": W, "height": H})
            page.goto((ROOT / "templates/overlay.html").as_uri())
            page.evaluate("() => document.fonts.ready")
            page.evaluate("(pl) => window.setPlan(pl)", plan)
            sig_js = """(t) => {
                window.draw(t);
                const cl = document.getElementById('cutaway-layer');
                const cs = document.getElementById('card-slot');
                const cw = document.getElementById('caption-wrap');
                const cb = document.getElementById('caption-box');
                const ct = document.getElementById('caption-text');
                const fx = document.getElementById('fx-layer');
                return cl.style.opacity+'|'+cl.innerHTML+'||'+cs.style.opacity+'|'+cs.style.transform+'|'+cs.innerHTML+'||'+cw.style.opacity+'|'+cw.style.transform+'|'+cb.className+'|'+ct.innerHTML+'||'+fx.innerHTML;
            }"""
            cache = {}
            for f in range(total_frames):
                sig = page.evaluate(sig_js, f / FPS)
                key = hashlib.md5(sig.encode("utf-8")).hexdigest()
                png = cache.get(key)
                if png is None:
                    png = cache_dir / f"{key}.png"
                    save_overlay_png(page.screenshot(omit_background=True), png)
                    cache[key] = png
                    unique += 1
                os.link(png, ov_dir / f"frame_{f:05d}.png")
            browser.close()
    else:
        # Pure-Python Pillow deduplicated renderer
        cache = {}
        for f in range(total_frames):
            t = f / FPS
            # Compute deterministic state key for deduplication (animate cutaways at 15fps)
            cut_idx = next((idx for idx, cw in enumerate(plan.get("cutaways") or []) if cw["start"] <= t < cw["end"]), None)
            card_id = next((c["id"] for c in (plan.get("cards") or []) if c["start"] <= t < c["end"]), None)
            beat_id = next((b["id"] for b in (plan.get("beats") or []) if b["start"] <= t < b["end"]), None)
            key = f"cw{cut_idx}_{f // 2}_b{beat_id}" if cut_idx is not None else f"c{card_id}_b{beat_id}"
            png = cache.get(key)
            if png is None:
                png = cache_dir / f"{key}.png"
                render_frame_pillow(t, plan, font_path).save(png)
                cache[key] = png
                unique += 1
            os.link(png, ov_dir / f"frame_{f:05d}.png")

    print(f"[overlay] Renderer={renderer}: rendered {unique} unique PNGs -> {total_frames} frames")
    return ov_dir


def render_short(
    input_mp4: Path,
    plan_json: Path,
    out_mp4: Path,
    renderer: str = "auto",
    preview_only: bool = False,
    preview_out: Path | None = None,
) -> None:
    font_path = ensure_font(ROOT / "assets/fonts")
    plan = json.loads(plan_json.read_text(encoding="utf-8"))

    chosen = renderer
    if chosen == "auto":
        chosen = "playwright" if has_playwright_chromium() else "pillow"
    print(f"[render] Using overlay renderer: {chosen}")

    with tempfile.TemporaryDirectory(prefix="v2s_") as td:
        work_dir = Path(td)
        base_mp4, dur = build_base_video(input_mp4, plan, work_dir)
        if preview_only:
            out_png = preview_out or out_mp4.with_suffix(".preview.png")
            render_preview_sheet(base_mp4, plan, dur, out_png, chosen, font_path, input_mp4=input_mp4)
            return

        total_frames = max(1, int(round(dur * FPS)))
        ov_dir = render_overlay_sequence(total_frames, plan, work_dir, chosen, font_path)
        master_wav = build_audio_mix(base_mp4, plan, dur, work_dir)

        ffmpeg = get_ffmpeg()
        out_mp4.parent.mkdir(parents=True, exist_ok=True)
        pip_cuts = [[float(cw["start"]), float(cw["end"])] for cw in (plan.get("cutaways") or []) if cw.get("pip", True)]
        mp_py = _find_mediapipe_python() if pip_cuts else None
        if pip_cuts and mp_py:
            cut_dir = work_dir / "cutout_frames"
            print("[render] Generating borderless person cutout PiP (Style A/B, MediaPipe multiclass)...")
            run_cmd([
                mp_py, str(ROOT / "scripts/person_cutout.py"),
                "--input", str(input_mp4),
                "--intervals-json", json.dumps(pip_cuts),
                "--out-dir", str(cut_dir),
                "--model-dir", str(ROOT / "assets/models"),
                "--width", "400", "--height", "534",
            ])
            run_cmd([
                ffmpeg, "-y",
                "-i", str(base_mp4),
                "-framerate", str(FPS), "-i", str(ov_dir / "frame_%05d.png"),
                "-framerate", str(FPS), "-i", str(cut_dir / "cut_%05d.png"),
                "-i", str(master_wav),
                "-filter_complex",
                f"[0:v][1:v]overlay=0:0:format=auto:shortest=1[with_ov];"
                f"[with_ov][2:v]overlay={W - 400}:{H - 534}:format=auto:shortest=1,tpad=stop_mode=clone:stop_duration=1,scale=in_range=auto:out_range=tv,format=yuv420p[outv]",
                "-map", "[outv]", "-map", "3:a:0",
                "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p",
                "-color_range", "tv", "-colorspace", "bt709", "-color_trc", "bt709", "-color_primaries", "bt709",
                "-movflags", "+faststart",
                "-c:a", "aac", "-b:a", "192k", "-ac", "2",
                "-t", f"{dur:.3f}", str(out_mp4),
            ])
        else:
            run_cmd([
                ffmpeg, "-y",
                "-i", str(base_mp4),
                "-framerate", str(FPS), "-i", str(ov_dir / "frame_%05d.png"),
                "-i", str(master_wav),
                "-filter_complex", "[0:v][1:v]overlay=0:0:format=auto:shortest=1,tpad=stop_mode=clone:stop_duration=1,scale=in_range=auto:out_range=tv,format=yuv420p[outv]",
                "-map", "[outv]", "-map", "2:a:0",
                "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p",
                "-color_range", "tv", "-colorspace", "bt709", "-color_trc", "bt709", "-color_primaries", "bt709",
                "-movflags", "+faststart",
                "-c:a", "aac", "-b:a", "192k", "-ac", "2",
                "-t", f"{dur:.3f}", str(out_mp4),
            ])

    out_srt = out_mp4.with_suffix(".srt")
    write_srt(plan.get("beats") or [], out_srt)
    frames = require_all_frames(out_mp4, dur)
    stats = measure_lufs(out_mp4)
    print(f"[done] MP4: {out_mp4} ({dur:.2f}s, {frames} frames, {stats['lufs']:.1f} LUFS, TP {stats['true_peak']:.1f} dBFS)")
    print(f"[done] SRT: {out_srt}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Render 9:16 styled mobile short MP4 + SRT.")
    ap.add_argument("input", help="Trimmed input video file")
    ap.add_argument("--plan", required=True, help="Storyboard plan JSON")
    ap.add_argument("--out", required=True, help="Output MP4 path")
    ap.add_argument("--renderer", choices=["auto", "playwright", "pillow"], default="auto")
    ap.add_argument("--preview", action="store_true", help="Render only a 4-frame preview PNG sheet")
    ap.add_argument("--preview-out", default=None, help="Output path for preview PNG")
    args = ap.parse_args()

    render_short(
        Path(args.input),
        Path(args.plan),
        Path(args.out),
        renderer=args.renderer,
        preview_only=args.preview,
        preview_out=Path(args.preview_out) if args.preview_out else None,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
