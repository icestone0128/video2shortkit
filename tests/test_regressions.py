"""Regression tests for issues found in a real 59.6s talking-head short.

Run: python3 -m unittest discover -s tests -v
"""
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from ffmpeg_utils import count_video_frames, get_ffmpeg
from fetch_font import ensure_font
from render_short import (
    ROOT, has_playwright_chromium, render_overlay_sequence, require_all_frames, save_overlay_png,
)
from smart_cut import drop_trailing_noise_spans


class TestDropTrailingNoiseSpans(unittest.TestCase):
    def test_drops_tiny_span_after_long_silence(self):
        # Real case: speech ends 72.809, 5s silence, 0.177s noise at file end.
        spans = [(69.611, 72.809), (77.685, 77.862)]
        self.assertEqual(drop_trailing_noise_spans(spans), [(69.611, 72.809)])

    def test_keeps_short_span_after_short_gap(self):
        spans = [(10.0, 12.0), (12.4, 12.6)]
        self.assertEqual(drop_trailing_noise_spans(spans), spans)

    def test_keeps_long_span_after_long_silence(self):
        spans = [(10.0, 12.0), (20.0, 22.0)]
        self.assertEqual(drop_trailing_noise_spans(spans), spans)

    def test_single_span_unchanged(self):
        self.assertEqual(drop_trailing_noise_spans([(0.0, 0.2)]), [(0.0, 0.2)])


def png_bytes(mode: str, color: tuple) -> bytes:
    buf = io.BytesIO()
    Image.new(mode, (64, 64), color).save(buf, "PNG")
    return buf.getvalue()


class TestOverlayPixelFormat(unittest.TestCase):
    """Real case: 11 frames lost in a 54s short, where cutaways turned fully opaque."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def test_opaque_rgb_screenshot_is_saved_as_rgba(self):
        dst = self.tmp / "a.png"
        save_overlay_png(png_bytes("RGB", (50, 37, 29)), dst)
        with Image.open(dst) as img:
            self.assertEqual((img.mode, img.getpixel((5, 5))), ("RGBA", (50, 37, 29, 255)))

    def test_transparent_screenshot_is_kept_byte_for_byte(self):
        shot = png_bytes("RGBA", (50, 37, 29, 128))
        dst = self.tmp / "a.png"
        save_overlay_png(shot, dst)
        self.assertEqual(dst.read_bytes(), shot)

    @unittest.skipUnless(has_playwright_chromium(), "needs Playwright Chromium")
    def test_browser_frames_share_one_format_through_a_cutaway(self):
        plan = {
            "duration": 1.0, "publish_mode": "private", "cards": [], "beats": [],
            "cutaways": [{"start": 0.1, "end": 0.9, "anim": "flow", "title": "t", "items": []}],
        }
        frames = render_overlay_sequence(30, plan, self.tmp, "playwright", ensure_font(ROOT / "assets/fonts"))
        modes, opaque = set(), 0
        for png in sorted(frames.glob("frame_*.png")):
            with Image.open(png) as img:
                modes.add(img.mode)
                opaque += img.mode == "RGBA" and img.getchannel("A").getextrema() == (255, 255)
        self.assertEqual(modes, {"RGBA"})
        self.assertGreater(opaque, 0, "the cutaway never became opaque, so this test proves nothing")


class TestRequireAllFrames(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def clip(self, drop: str) -> Path:
        out = self.tmp / "clip.mp4"
        subprocess.run([
            get_ffmpeg(), "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=64x64:r=30:d=2",
            "-vf", f"select='not({drop})'", "-fps_mode", "vfr", "-pix_fmt", "yuv420p", str(out),
        ], check=True)
        return out

    def test_counts_every_frame(self):
        clip = self.clip("0")
        self.assertEqual(count_video_frames(clip), 60)
        self.assertEqual(require_all_frames(clip, 2.0), 60)

    def test_stops_when_frames_are_missing(self):
        clip = self.clip("between(n,30,33)")
        with self.assertRaises(SystemExit) as stop:
            require_all_frames(clip, 2.0)
        self.assertIn("4 frames are missing", str(stop.exception))


if __name__ == "__main__":
    unittest.main()
