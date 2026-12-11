"""Local CPU segmentation. All geometry uses pixel coordinates of the input frame."""

from __future__ import annotations

from dataclasses import dataclass, field
from math import atan2, degrees, dist
from typing import TYPE_CHECKING

import cv2
import numpy as np

if TYPE_CHECKING:
    from grounder.adapter import Hints


MAX_JUMP_PX = 120


@dataclass
class FrameResult:
    frame_idx: int
    timestamp_ms: float
    status: str
    mask: np.ndarray = field(repr=False)
    centroid_px: tuple[float, float] = (0.0, 0.0)
    centroid_norm: tuple[float, float] = (0.0, 0.0)
    bbox: tuple[int, int, int, int] = (0, 0, 0, 0)
    orientation_deg: float = 0.0
    area_px: int = 0
    area_pct: float = 0.0
    velocity_px: tuple[float, float] = (0.0, 0.0)
    vlm_sync_age_ms: float | None = None
    fps_instant: float = 0.0


class SegmenterTracker:
    def __init__(self, min_area_px=64, lost_after=10, max_jump_px=MAX_JUMP_PX):
        if min_area_px < 1 or lost_after < 1 or max_jump_px < 0:
            raise ValueError("Invalid area, loss count or maximum displacement")
        self._min_area = min_area_px
        self._lost_after = lost_after
        self._max_jump = max_jump_px
        self._index = 0
        self._misses = 0
        self._last_center = None
        self._kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))

    def _candidate(self, frame, hints, mask):
        if not hints or not hints.hsv_ranges:
            return None
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        for low, high in hints.hsv_ranges:
            cv2.bitwise_or(mask, cv2.inRange(hsv, low, high), dst=mask)
        for operation in (cv2.MORPH_OPEN, cv2.MORPH_CLOSE):
            cv2.morphologyEx(mask, operation, self._kernel, dst=mask)

        count, labels, stats, centers = cv2.connectedComponentsWithStats(mask, connectivity=8)
        if count == 1:
            return None
        label = 1 + int(stats[1:, cv2.CC_STAT_AREA].argmax())
        x, y, w, h, area = map(int, stats[label])
        center = tuple(map(float, centers[label]))
        if area < self._min_area:
            return None
        if self._last_center is not None and dist(center, self._last_center) > self._max_jump:
            return None

        mask.fill(0)
        roi = mask[y:y + h, x:x + w]
        roi[:] = (labels[y:y + h, x:x + w] == label) * 255
        moments = cv2.moments(roi, binaryImage=True)
        angle = degrees(atan2(2 * moments["mu11"], moments["mu20"] - moments["mu02"])) / 2
        return center, (x, y, w, h), area, angle

    def process_frame(self, frame: np.ndarray, timestamp_ms: float, hints: Hints | None) -> FrameResult:
        height, width = frame.shape[:2]
        result = FrameResult(self._index, timestamp_ms, "TRACKING", np.zeros((height, width), np.uint8))
        self._index += 1
        candidate = self._candidate(frame, hints, result.mask)
        if candidate is None:
            self._misses += 1
            result.mask.fill(0)
            result.status = "REACQUIRING"
            if self._misses >= self._lost_after:
                result.status = "LOST"
                self._last_center = None
            return result

        center, result.bbox, result.area_px, result.orientation_deg = candidate
        result.centroid_px = center
        result.centroid_norm = (center[0] / max(width - 1, 1), center[1] / max(height - 1, 1))
        result.area_pct = 100 * result.area_px / (width * height)
        if self._last_center is not None and self._misses == 0:
            result.velocity_px = (center[0] - self._last_center[0], center[1] - self._last_center[1])
        self._last_center = center
        self._misses = 0
        return result
