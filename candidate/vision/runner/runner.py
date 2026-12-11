"""Shared frame API, annotated video and JSONL writer."""
import argparse
import json
import math
import sys
import time
from dataclasses import fields
from pathlib import Path

import cv2

VISION_DIR = Path(__file__).resolve().parents[1]
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(VISION_DIR))

if __package__ and "." in __package__:
    from ..grounder.adapter import VisionGrounder
    from ..segmenter_tracker.engine import FrameResult, SegmenterTracker
else:
    from grounder.adapter import VisionGrounder
    from segmenter_tracker.engine import FrameResult, SegmenterTracker

WORK_SIZE = (640, 480)


def working_frame(frame):
    if frame.shape[1::-1] == WORK_SIZE:
        return frame
    return cv2.resize(frame, WORK_SIZE, interpolation=cv2.INTER_AREA)


class VisionPipeline:
    def __init__(self, grounder, *, lost_after=10):
        self._grounder = grounder
        self._lost_after = lost_after
        self._description = None
        self._index = 0

    def process_frame(self, frame, timestamp_ms, description) -> FrameResult:
        started = time.perf_counter()
        description = description.strip()
        if description != self._description:
            self._grounder.request(description)
            self._description = description
            self._tracker = SegmenterTracker(lost_after=self._lost_after)
            self._grounding = None
            self._status = None
            self._reported_error = None

        latest = self._grounder.poll()
        if latest is not None and latest.description == description:
            if latest.hints is not None:
                self._grounding = latest
            elif latest is not self._reported_error:
                print(f"Grounding failed: {latest.error}", file=sys.stderr)
                self._reported_error = latest

        hints = self._grounding.hints if self._grounding else None
        result = self._tracker.process_frame(working_frame(frame), timestamp_ms, hints)
        result.frame_idx = self._index
        self._index += 1
        if self._grounding:
            result.vlm_sync_age_ms = (time.monotonic() - self._grounding.completed_at) * 1000
        if result.status == "LOST" and self._status != "LOST":
            self._grounder.request(description, refresh=True)
        self._status = result.status
        result.fps_instant = 1 / max(time.perf_counter() - started, 1e-9)
        return result


def overlay(frame, result):
    image = frame.copy()
    if result.area_px:
        color = (50, 220, 90)
        x, y, w, h = result.bbox
        roi = image[y:y+h, x:x+w]
        mask = result.mask[y:y+h, x:x+w]
        tint = roi.copy()
        tint[mask != 0] = color
        cv2.addWeighted(roi, 0.6, tint, 0.4, 0, dst=roi)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(roi, contours, -1, color, 2)
        center = tuple(round(v) for v in result.centroid_px)
        cv2.drawMarker(image, center, (0, 255, 255), cv2.MARKER_CROSS, 16, 2)
        theta = math.radians(result.orientation_deg)
        length = max(w, h) / 2
        end = (round(center[0]+length*math.cos(theta)), round(center[1]+length*math.sin(theta)))
        cv2.arrowedLine(image, center, end, (255, 200, 0), 2)
    cv2.rectangle(image, (0, 0), (330, 30), (30, 30, 30), -1)
    cv2.putText(image, f"{result.status}   {result.fps_instant:.1f} processing FPS",
                (8, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)
    return image


def run_capture(source, live, prompt, output, grounder):
    capture = cv2.VideoCapture(source)
    writer = None
    try:
        if not capture.isOpened():
            raise ValueError(f"Could not open input {source!r}")
        fps = capture.get(cv2.CAP_PROP_FPS)
        if not (math.isfinite(fps) and fps > 0):
            fps = 30.0
        pipeline = VisionPipeline(grounder)
        started = time.monotonic()
        previous_ms = None
        count = 0
        output.mkdir(parents=True, exist_ok=True)
        with (output / "tracks.jsonl").open("w", encoding="utf-8") as tracks:
            writer = cv2.VideoWriter(str(output / "annotated.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), fps, WORK_SIZE)
            if not writer.isOpened():
                raise OSError("Cannot initialize the MP4 writer")
            while True:
                ok, frame = capture.read()
                if not ok:
                    break
                frame = working_frame(frame)
                timestamp = (time.monotonic()-started)*1000 if live else capture.get(cv2.CAP_PROP_POS_MSEC)
                if not math.isfinite(timestamp) or timestamp < 0 or (previous_ms is not None and timestamp <= previous_ms):
                    timestamp = previous_ms + 1000/fps if previous_ms is not None else 0.0
                previous_ms = timestamp
                result = pipeline.process_frame(frame, timestamp, prompt)
                row = {f.name: getattr(result, f.name) for f in fields(result) if f.name != "mask"}
                tracks.write(json.dumps(row, allow_nan=False) + "\n")
                writer.write(overlay(frame, result))
                count += 1
        if count == 0:
            raise ValueError("Input yielded no frames")
        return count
    finally:
        capture.release()
        if writer is not None:
            writer.release()


def main():
    parser = argparse.ArgumentParser(description="Segment a described object from video or live capture")
    parser.add_argument("--prompt", required=True)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--video")
    inputs.add_argument("--live", help="camera index or stream URL")
    parser.add_argument("--out", type=Path, default=VISION_DIR / "out")
    args = parser.parse_args()
    live = args.live is not None
    source = args.live if live else args.video
    if live and source.isdecimal():
        source = int(source)
    try:
        with VisionGrounder() as grounder:
            count = run_capture(source, live, args.prompt, args.out, grounder)
        print(f"Wrote {count} frames to {args.out}")
    except KeyboardInterrupt:
        print("Capture stopped.", file=sys.stderr)
    except (ValueError, OSError, cv2.error) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
