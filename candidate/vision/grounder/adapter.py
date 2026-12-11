"""Convert an object description to visual hints off the frame-processing thread."""

import asyncio
import base64
import json
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import httpx
from dotenv import dotenv_values


HSV = tuple[int, int, int]
HSVRange = tuple[HSV, HSV]
ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
SYSTEM_PROMPT = """Extract visual search hints for the target of the user's description.
Return only a JSON object with colors (array of color names), shape (short string),
and hsv_ranges (array of inclusive [lower, upper] HSV triples in OpenCV units).
Hue is 0..179, saturation and value are 0..255. Split wrapping hues into two ranges.
Describe the target itself, excluding nearby objects used as references. Use empty
arrays or an empty string for unknown attributes. Do not invent a color for an
object whose color is ambiguous. These are search hints, not a detection."""

# Inclusive OpenCV HSV bounds. Red crosses the 179/0 seam.
PALETTE: dict[str, tuple[HSVRange, ...]] = {
    "red": (((0, 80, 50), (10, 255, 255)), ((170, 80, 50), (179, 255, 255))),
    "orange": (((11, 90, 60), (22, 255, 255)),),
    "yellow": (((23, 80, 60), (35, 255, 255)),),
    "green": (((36, 50, 40), (85, 255, 255)),),
    "blue": (((90, 60, 40), (130, 255, 255)),),
    "purple": (((131, 60, 40), (155, 255, 255)),),
    "pink": (((156, 50, 80), (169, 255, 255)),),
    "black": (((0, 0, 0), (179, 255, 45)),),
    "white": (((0, 0, 195), (179, 50, 255)),),
    "gray": (((0, 0, 46), (179, 55, 194)),),
}
ALIASES = {"grey": "gray", "silver": "gray", "crimson": "red", "violet": "purple"}
SHAPES = {
    "circle": "round", "round": "round", "ball": "round", "disk": "round",
    "triangle": "triangular", "triangular": "triangular", "square": "square",
    "rectangle": "rectangular", "rectangular": "rectangular", "box": "rectangular",
    "mug": "cylindrical", "cup": "cylindrical", "bottle": "cylindrical",
    "wrench": "elongated", "pen": "elongated",
}


@dataclass(frozen=True)
class Hints:
    colors: tuple[str, ...]
    hsv_ranges: tuple[HSVRange, ...]
    shape: str


@dataclass(frozen=True)
class GroundingResult:
    description: str
    source: str
    hints: Hints | None
    completed_at: float  # time.monotonic() seconds
    error: str | None = None


def _offline_hints(description: str) -> Hints:
    target = re.split(r"\b(?:near|beside|behind|holding|next to)\b", description.lower(), maxsplit=1)[0]
    words = [ALIASES.get(word, word) for word in re.findall(r"[a-z]+", target)]
    colors = tuple(dict.fromkeys(word for word in words if word in PALETTE))
    ranges = tuple(bounds for color in colors for bounds in PALETTE[color])
    shape = next((SHAPES[word] for word in words if word in SHAPES), "")
    return Hints(colors, ranges, shape)


def _parse_hints(content: str) -> Hints:
    data = json.loads(content)
    if not isinstance(data, dict):
        raise ValueError("Expected a grounding object")
    colors, ranges, shape = data["colors"], data["hsv_ranges"], data["shape"]
    if not isinstance(colors, list) or not all(isinstance(color, str) for color in colors):
        raise ValueError("Invalid color names")
    if not isinstance(ranges, list) or not isinstance(shape, str):
        raise ValueError("Invalid grounding fields")
    bounds = []
    for lower, upper in ranges:
        if not all(isinstance(vector, list) and len(vector) == 3 for vector in (lower, upper)):
            raise ValueError("Expected HSV triples")
        for low, high, limit in zip(lower, upper, (179, 255, 255)):
            if type(low) is not int or type(high) is not int or not 0 <= low <= high <= limit:
                raise ValueError("Invalid HSV bounds")
        bounds.append((tuple(lower), tuple(upper)))
    return Hints(tuple(colors), tuple(bounds), shape)


class VisionGrounder:
    """Call request() and poll() from the frame loop. Call close() on shutdown."""

    def __init__(self, env_file: Path = ENV_FILE):
        config = {**dotenv_values(env_file), **os.environ}
        self._key = (config.get("VISION_API_KEY") or "").strip()
        raw_url = (config.get("VISION_API_URL") or "").strip()
        # Normalise: always end with /chat/completions so the user can set
        # either the base URL or the full path without doubling the suffix.
        if raw_url and not raw_url.endswith("/chat/completions"):
            raw_url = raw_url.rstrip("/") + "/chat/completions"
        self._url = raw_url
        self._model = (config.get("VISION_MODEL") or "").strip()
        self._mock = not self._key or (config.get("MOCK") or "").strip().lower() == "true"
        if not self._mock and not (self._url and self._model):
            raise ValueError("Live grounding requires VISION_API_URL and VISION_MODEL")
        if not self._mock:
            print(f"[grounder] endpoint: {self._url}  model: {self._model}", flush=True)

        self._condition = threading.Condition()
        self._description = ""
        self._generation = 0
        self._pending = False
        self._in_flight = False
        self._closed = False
        self._result: GroundingResult | None = None
        self._thread = threading.Thread(target=self._worker, name="vision-grounder", daemon=True)
        self._thread.start()

    def request(self, description: str, *, refresh: bool = False) -> None:
        """Queue the latest prompt. Repeated frame requests share one result."""
        description = description.strip()
        if not description:
            raise ValueError("An object description is required")
        with self._condition:
            if self._closed:
                raise RuntimeError("VisionGrounder is closed")
            if description == self._description:
                if not refresh or self._pending or self._in_flight:
                    return
            else:
                self._result = None
            self._description = description
            self._generation += 1
            self._pending = True
            self._condition.notify()

    def poll(self) -> GroundingResult | None:
        """Read the latest completion immediately. A same-prompt refresh keeps the old result."""
        with self._condition:
            return self._result

    async def _live_hints(self, description: str, frame_b64: str | None = None) -> Hints:
        """POST to the chat completions endpoint with optional base64 image."""
        if frame_b64:
            user_content = [
                {"type": "text", "text": description},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{frame_b64}"}},
            ]
        else:
            user_content = description
        payload = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_content},
            ],
        }
        # Retry with exponential backoff: 1 s, 2 s, 4 s
        last_exc: Exception | None = None
        for attempt in range(3):
            if attempt:
                await asyncio.sleep(2 ** (attempt - 1))
            try:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    response = await client.post(
                        self._url,
                        headers={"Authorization": f"Bearer {self._key}"},
                        json=payload,
                    )
                    response.raise_for_status()
                    return _parse_hints(response.json()["choices"][0]["message"]["content"])
            except (httpx.HTTPStatusError, httpx.TransportError) as exc:
                last_exc = exc
        raise last_exc  # type: ignore[misc]

    def _worker(self) -> None:
        while True:
            with self._condition:
                self._condition.wait_for(lambda: self._closed or self._pending)
                if self._closed:
                    return
                generation, description = self._generation, self._description
                self._pending, self._in_flight = False, True

            source = "mock" if self._mock else "api"
            hints, error = None, None
            try:
                if self._mock:
                    hints = _offline_hints(description)
                else:
                    hints = asyncio.run(asyncio.wait_for(self._live_hints(description), timeout=15))
            except httpx.HTTPStatusError as exc:
                error = f"Grounding API returned HTTP {exc.response.status_code}"
            except (httpx.TimeoutException, TimeoutError):
                error = "Grounding API timed out"
            except (httpx.RequestError, httpx.InvalidURL):
                error = "Grounding API connection failed"
            except (KeyError, IndexError, TypeError, ValueError):
                error = "Grounding API returned invalid hints"
            except Exception as exc:  # 502 / unexpected upstream errors — never crash the loop
                error = f"Grounding API error: {type(exc).__name__}"

            with self._condition:
                self._in_flight = False
                if generation == self._generation and not self._closed:
                    # On failure keep the previous good hints so the frame loop
                    # can continue with the last known grounding (fallback).
                    prev_hints = self._result.hints if self._result else None
                    self._result = GroundingResult(
                        description, source,
                        hints if hints is not None else prev_hints,
                        time.monotonic(),
                        error,
                    )

    def close(self) -> None:
        """Stop accepting work and join the worker outside the frame loop."""
        with self._condition:
            self._closed = True
            self._condition.notify()
        self._thread.join()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()
