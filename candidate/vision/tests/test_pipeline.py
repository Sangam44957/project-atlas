import json
import math
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from grounder.adapter import GroundingResult, Hints, VisionGrounder
from runner.runner import VisionPipeline, run_capture
from segmenter_tracker.engine import SegmenterTracker


WHITE = Hints(("white",), (((0, 0, 195), (179, 50, 255)),), "rectangular")


def rectangle(center=(240, 200), angle=28):
    frame = np.zeros((480, 640, 3), np.uint8)
    corners = cv2.boxPoints((center, (154, 72), angle))
    cv2.fillConvexPoly(frame, np.rint(corners).astype(np.int32), (255, 255, 255))
    return frame


def write_clip(path):
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 25, (320, 240))
    if not writer.isOpened():
        raise RuntimeError("Test input codec unavailable")
    try:
        for i in range(60):
            frame = np.zeros((240, 320, 3), np.uint8)
            if not 18 <= i < 34:
                x = 65 + i
                cv2.rectangle(frame, (x, 90), (x+60, 115), (0, 0, 235), -1)
            writer.write(frame)
    finally:
        writer.release()


class PipelineTests(unittest.TestCase):
    def test_mask_geometry_and_noise(self):
        # Rasterize by testing pixel centers in the rectangle's own coordinate system.
        yy, xx = np.ogrid[-200:280, -240:400]
        angle = math.radians(28)
        inside = ((abs(xx*math.cos(angle) + yy*math.sin(angle)) <= 77)
                  & (abs(-xx*math.sin(angle) + yy*math.cos(angle)) <= 36))
        frame = np.repeat((inside.astype(np.uint8) * 255)[:, :, None], 3, axis=2)
        truth = frame[:, :, 0].copy()
        analytic_area = 154 * 72
        frame[20:28, 20:28] = 255  # A second, smaller component.
        frame[100, 99] = 255
        frame[200, 240] = 0  # Pin hole inside the target.
        result = SegmenterTracker().process_frame(frame, 123, WHITE)
        self.assertEqual(result.status, "TRACKING")
        self.assertLess(math.dist(result.centroid_px, (240, 200)), 2)
        self.assertLess(abs(result.area_px - analytic_area) / analytic_area, 0.01)
        self.assertLess(abs(result.area_px - cv2.countNonZero(truth)) / analytic_area, 0.01)
        self.assertLess(abs((result.orientation_deg - 28 + 90) % 180 - 90), 3)
        self.assertEqual(result.mask[200, 240], 255)
        self.assertEqual(result.mask[23, 23], 0)
        self.assertEqual(result.mask[100, 99], 0)
        self.assertEqual(result.area_px, cv2.countNonZero(result.mask))
        self.assertAlmostEqual(result.area_pct, result.area_px * 100 / (640*480))
        np.testing.assert_allclose(result.centroid_norm, np.array(result.centroid_px) / [639, 479])
        self.assertEqual(result.bbox, cv2.boundingRect(result.mask))
        self.assertEqual(result.velocity_px, (0, 0))

    def test_loss_teleport_and_return(self):
        engine = SegmenterTracker()
        valid = rectangle()
        far = rectangle((490, 210))
        blank = np.zeros_like(valid)
        small = blank.copy()
        small[50:55, 50:55] = 255
        samples = [valid, rectangle((244, 203)), far, small] + [blank]*10 + [far]
        results = [engine.process_frame(frame, i*40, WHITE) for i, frame in enumerate(samples)]
        self.assertEqual(results[1].velocity_px, (4, 3))
        self.assertEqual([r.status for r in results], ["TRACKING"]*2 + ["REACQUIRING"]*9 + ["LOST"]*3 + ["TRACKING"])
        for r in results[2:-1]:
            self.assertEqual(cv2.countNonZero(r.mask), 0)
            self.assertEqual((r.area_px, r.area_pct, r.orientation_deg), (0, 0, 0))
            self.assertEqual(r.bbox, (0, 0, 0, 0))
            self.assertEqual(r.centroid_px, (0, 0))
            self.assertEqual(r.centroid_norm, (0, 0))
            self.assertEqual(r.velocity_px, (0, 0))
        self.assertEqual(results[-1].velocity_px, (0, 0))
        engine = SegmenterTracker(lost_after=2, max_jump_px=2)
        self.assertEqual(engine.process_frame(valid, 0, WHITE).status, "TRACKING")
        self.assertEqual(engine.process_frame(rectangle((244, 203)), 40, WHITE).status, "REACQUIRING")
        self.assertEqual(engine.process_frame(valid, 80, None).status, "LOST")

    def test_grounding_events_age_and_prompt_switch(self):
        class Grounder:
            def __init__(self):
                self.calls = []
                self.result = None

            def request(self, description, *, refresh=False):
                self.calls.append((description, refresh))

            def poll(self):
                return self.result

        grounder = Grounder()
        pipeline = VisionPipeline(grounder, lost_after=2)
        frame = rectangle()
        blank = np.zeros_like(frame)
        self.assertIsNone(pipeline.process_frame(frame, 0, "white box").vlm_sync_age_ms)
        grounder.result = GroundingResult("white box", "mock", WHITE, time.monotonic()-0.5)
        result = pipeline.process_frame(frame, 20, "white box")
        self.assertGreaterEqual(result.vlm_sync_age_ms, 500)
        for i in range(3):
            lost = pipeline.process_frame(blank, 40+i*20, "white box")
        self.assertEqual(lost.status, "LOST")
        self.assertEqual(grounder.calls, [("white box", False), ("white box", True)])
        grounder.result = GroundingResult("white box", "api", None, time.monotonic(), "HTTP 429")
        with patch("sys.stderr"):
            recovered = pipeline.process_frame(frame, 100, "white box")
        self.assertEqual(recovered.status, "TRACKING")
        self.assertGreaterEqual(recovered.vlm_sync_age_ms, 500)
        changed = pipeline.process_frame(frame, 120, "blue mug")
        self.assertIsNone(changed.vlm_sync_age_ms)
        self.assertEqual((changed.area_px, changed.frame_idx), (0, 6))

    def test_capture_inputs_and_outputs(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"MOCK": "true"}):
            root = Path(tmp)
            clip = root / "input.mp4"
            write_clip(clip)
            for live in (False, True):
                # A file-backed OpenCV capture stands in for a physical camera.
                output = root / ("live" if live else "video")
                with self.subTest(live=live), VisionGrounder() as grounder:
                    count = run_capture(str(clip), live, "red box", output, grounder)
                    self.assertEqual(count, 60)
                    rows = [json.loads(row) for row in (output / "tracks.jsonl").read_text().splitlines()]
                    self.assertEqual([r["frame_idx"] for r in rows], list(range(count)))
                    self.assertTrue(all(b["timestamp_ms"] > a["timestamp_ms"] for a,b in zip(rows, rows[1:])))
                    self.assertEqual(rows[17]["status"], "TRACKING")
                    self.assertEqual(rows[18]["status"], "REACQUIRING")
                    self.assertEqual(rows[27]["status"], "LOST")
                    self.assertEqual(rows[34]["status"], "TRACKING")
                    self.assertTrue(all(r["area_px"] == 0 for r in rows[18:34]))
                    self.assertEqual(rows[17]["bbox"][2]//10, 12)  # 2x resize.
                    decoded = cv2.VideoCapture(str(output / "annotated.mp4"))
                    try:
                        for _ in rows:
                            ok, image = decoded.read()
                            self.assertTrue(ok)
                            self.assertEqual(image.shape, (480, 640, 3))
                        self.assertFalse(decoded.read()[0])
                    finally:
                        decoded.release()

    def test_cpu_benchmark(self):
        # Prebuild a small repeating motion sequence to exclude synthetic drawing time.
        frames = [rectangle((220 + i, 200)) for i in range(12)]
        with patch.dict(os.environ, {"MOCK": "true"}), VisionGrounder() as grounder:
            pipeline = VisionPipeline(grounder)
            deadline = time.monotonic()+2
            while pipeline.process_frame(frames[0], 0, "white rectangle").area_px == 0:
                self.assertLess(time.monotonic(), deadline, "No mock hints before benchmark")
            times = []
            start = time.perf_counter()
            for i in range(300):
                before = time.perf_counter()
                result = pipeline.process_frame(frames[i % len(frames)], (i+1)*40, "white rectangle")
                times.append((time.perf_counter()-before)*1000)
                self.assertEqual(result.status, "TRACKING")
            fps = 300 / (time.perf_counter()-start)
        mean, p95 = np.mean(times), np.percentile(times, 95)
        print(f"CPU 640x480, 300 frames: mean {mean:.3f} ms, p95 {p95:.3f} ms, {fps:.1f} FPS")
        self.assertLessEqual(p95, 66.0)
        self.assertGreaterEqual(fps, 15.0)


if __name__ == "__main__":
    unittest.main()
