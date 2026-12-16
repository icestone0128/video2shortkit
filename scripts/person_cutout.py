#!/usr/bin/env python3
"""Lightweight CPU person background removal for corner PiP cutaways using MediaPipe Selfie Segmenter.

Zero GPU required (~250 KB tflite model auto-downloaded into assets/models/).
Produces transparent RGBA cutout frames (no artificial box frame) for clean Style A/B PiP compositing.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

MODEL_URL = "https://storage.googleapis.com/mediapipe-models/image_segmenter/selfie_multiclass_256x256/float32/latest/selfie_multiclass_256x256.tflite"


def ensure_segmenter_model(model_dir: Path) -> Path:
    model_dir.mkdir(parents=True, exist_ok=True)
    model_path = model_dir / "selfie_multiclass_256x256.tflite"
    if model_path.exists() and model_path.stat().st_size > 1_000_000:
        return model_path
    print(f"[cutout] Downloading MediaPipe selfie_multiclass_256x256.tflite -> {model_path} ...")
    urllib.request.urlretrieve(MODEL_URL, model_path)
    return model_path


class _LiteRTSegmenter:
    """Fallback: run the same selfie_multiclass tflite model via LiteRT CPU.

    Needed in sandboxes without libEGL/libGLESv2, where MediaPipe's C library
    cannot load. Input is float32 RGB in [0, 1] at 256x256; output is
    per-class logits, softmaxed here into background/hair probabilities.
    """

    def __init__(self, model_path: Path):
        from ai_edge_litert.interpreter import Interpreter

        self._it = Interpreter(model_path=str(model_path))
        self._it.allocate_tensors()
        self._inp = self._it.get_input_details()[0]["index"]
        self._out = self._it.get_output_details()[0]["index"]

    def predict_bg_hair(self, rgb_sub):
        import cv2
        import numpy as np

        small = cv2.resize(rgb_sub, (256, 256), interpolation=cv2.INTER_AREA)
        arr = (small.astype(np.float32) / 255.0)[None]
        self._it.set_tensor(self._inp, arr)
        self._it.invoke()
        logits = self._it.get_tensor(self._out)[0].astype(np.float32)
        logits -= logits.max(axis=2, keepdims=True)
        exp = np.exp(logits)
        prob = exp / exp.sum(axis=2, keepdims=True)
        h, w = rgb_sub.shape[:2]
        bg = cv2.resize(prob[:, :, 0], (w, h), interpolation=cv2.INTER_LINEAR)
        hair = cv2.resize(prob[:, :, 1], (w, h), interpolation=cv2.INTER_LINEAR)
        return bg, hair


def _create_segmenter(model_path: Path):
    try:
        import mediapipe as mp
        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision

        opts = vision.ImageSegmenterOptions(
            base_options=mp_python.BaseOptions(model_asset_path=str(model_path)),
            output_confidence_masks=True,
        )
        return mp, vision.ImageSegmenter.create_from_options(opts)
    except Exception as e:
        print(f"[cutout] MediaPipe segmenter unavailable ({e}); falling back to LiteRT CPU")
        return None, _LiteRTSegmenter(model_path)


def _segment_rgb_to_rgba(mp, seg, rgb_arr, out_w: int, out_h: int):
    import cv2
    import numpy as np

    h, w = rgb_arr.shape[:2]
    # Keep full top headroom from y0=0 so the top of the head/hair is never cropped
    crop_w = int(w * 0.94)
    crop_h = min(h, int(crop_w * 4 / 3))
    x0 = (w - crop_w) // 2
    y0 = 0
    sub = rgb_arr[y0:y0 + crop_h, x0:x0 + crop_w]

    if mp is None:
        bg_prob, hair_prob = seg.predict_bg_hair(sub)
    else:
        res = seg.segment(mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(sub)))
        # Multi-class model: class 0 = background; class 1 = hair; 2..5 = body, face, clothes, accessories
        bg_prob = res.confidence_masks[0].numpy_view()
        hair_prob = res.confidence_masks[1].numpy_view()
    if bg_prob.ndim == 3:
        bg_prob = bg_prob[:, :, 0]
    if hair_prob.ndim == 3:
        hair_prob = hair_prob[:, :, 0]
    # Preserve full hair crown by dilating low-confidence wispy hair region and merging into foreground
    hair_soft = np.clip((hair_prob - 0.05) / 0.30, 0.0, 1.0).astype(np.float32)
    k_hair = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
    hair_soft = cv2.dilate(hair_soft, k_hair, iterations=1)
    fg_prob = np.maximum(1.0 - bg_prob, hair_soft)
    alpha = np.clip((fg_prob - 0.12) / 0.38, 0.0, 1.0).astype(np.float32)
    k_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (35, 35))
    alpha = cv2.morphologyEx(alpha, cv2.MORPH_CLOSE, k_close)
    alpha = cv2.GaussianBlur(alpha, (7, 7), 0)
    # Soft bottom fade (last 10% of height) so waist blends naturally instead of hard cut
    fade_rows = max(8, int(alpha.shape[0] * 0.10))
    ramp = np.linspace(1.0, 0.0, fade_rows, dtype=np.float32)[:, None]
    alpha[-fade_rows:, :] *= ramp

    sub_rs = cv2.resize(sub, (out_w, out_h), interpolation=cv2.INTER_AREA)
    alpha_rs = cv2.resize(alpha, (out_w, out_h), interpolation=cv2.INTER_AREA)
    rgba = np.dstack([sub_rs, (np.clip(alpha_rs, 0.0, 1.0) * 255).astype(np.uint8)])
    return rgba


def render_cutout_video(
    input_mp4: Path,
    intervals: list[tuple[float, float]],
    out_dir: Path,
    model_dir: Path,
    fps: int = 30,
    out_w: int = 400,
    out_h: int = 534,
) -> Path:
    """Render RGBA PNG frames (only populated during cutaway intervals; transparent elsewhere)."""
    import cv2
    import numpy as np
    from PIL import Image

    model_path = ensure_segmenter_model(model_dir)
    mp, seg = _create_segmenter(model_path)

    out_dir.mkdir(parents=True, exist_ok=True)
    blank = out_dir / "_blank.png"
    Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0)).save(blank)

    cap = cv2.VideoCapture(str(input_mp4))
    src_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 1
    src_fps = float(cap.get(cv2.CAP_PROP_FPS)) or float(fps)
    # Output sequence is played at `fps`; map each output frame to the source
    # frame at the same timestamp so PiP timing/fade stay in sync even when
    # the source frame rate is not exactly `fps` (e.g. 29.87 vs 30).
    total_frames = int(round(src_frames / src_fps * fps))

    last_rgba = None
    active_count = 0
    last_src_idx = -1
    bgr = None
    for f in range(total_frames):
        t = f / float(fps)
        active = next(((s, e) for s, e in intervals if s <= t < e), None)
        in_cut = active is not None
        dst = out_dir / f"cut_{f:05d}.png"
        if not in_cut:
            if dst.exists():
                dst.unlink()
            dst.hardlink_to(blank)
            last_rgba = None
            continue
        # Run segmentation every 2 frames (15fps matte on 30fps video — super fast & smooth)
        if last_rgba is None or (f % 2 == 0):
            src_idx = min(src_frames - 1, int(round(t * src_fps)))
            if src_idx != last_src_idx:
                cap.set(cv2.CAP_PROP_POS_FRAMES, src_idx)
                ok, bgr = cap.read()
                if not ok:
                    break
                last_src_idx = src_idx
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            last_rgba = _segment_rgb_to_rgba(mp, seg, rgb, out_w, out_h)
            fade = min(1.0, (t - active[0]) / 0.14, (active[1] - t) / 0.14)
            out_rgba = last_rgba.copy()
            if fade < 1.0:
                out_rgba[:, :, 3] = (out_rgba[:, :, 3].astype(np.float32) * max(0.0, fade)).astype(np.uint8)
            Image.fromarray(out_rgba, mode="RGBA").save(dst)
            active_count += 1
        else:
            prev = out_dir / f"cut_{f - 1:05d}.png"
            if dst.exists():
                dst.unlink()
            dst.hardlink_to(prev)
    cap.release()
    print(f"[cutout] Segmented {active_count} unique person frames -> {total_frames} total")
    return out_dir


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate transparent person cutout frames for cutaway PiP.")
    ap.add_argument("--input", required=True, help="Input MP4 (1080x1920 base video)")
    ap.add_argument("--intervals-json", required=True, help="JSON list of [start, end] pairs")
    ap.add_argument("--out-dir", required=True, help="Output directory for RGBA PNG sequence")
    ap.add_argument("--model-dir", required=True, help="Directory to cache selfie_segmenter.tflite")
    ap.add_argument("--single-time", type=float, default=None, help="If set, export single RGBA PNG to --out-dir/single.png")
    ap.add_argument("--width", type=int, default=400)
    ap.add_argument("--height", type=int, default=534)
    args = ap.parse_args()

    if args.single_time is not None:
        import cv2
        from PIL import Image
        model_path = ensure_segmenter_model(Path(args.model_dir))
        mp, seg = _create_segmenter(model_path)
        cap = cv2.VideoCapture(args.input)
        cap.set(cv2.CAP_PROP_POS_MSEC, args.single_time * 1000.0)
        ok, bgr = cap.read()
        cap.release()
        if not ok:
            return 1
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        rgba = _segment_rgb_to_rgba(mp, seg, rgb, args.width, args.height)
        out_p = Path(args.out_dir)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(rgba, mode="RGBA").save(out_p)
        return 0

    intervals = [tuple(pair) for pair in json.loads(args.intervals_json)]
    render_cutout_video(Path(args.input), intervals, Path(args.out_dir), Path(args.model_dir), out_w=args.width, out_h=args.height)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
