"""Regression tests for issues found in a real 59.6s talking-head short.

Run: python3 -m unittest discover -s tests -v
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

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


if __name__ == "__main__":
    unittest.main()
