# Level 3 · Prompt-driven video tracking

Locate a described object using asynchronously grounded HSV hints and per-frame CPU segmentation. Both video and live capture call `VisionPipeline.process_frame(frame, timestamp_ms, description)`. The output is a cleaned pixel mask, its geometry, and tracking state. [Level 3 brief](../../assessment/level-03/TASK.md)

## Setup and run

From the repository root, use Python 3.11 or newer.

```sh
cd candidate/vision
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

Run either input mode from this directory. A camera index or an OpenCV-readable stream URL is accepted by `--live`. Ctrl-C ends live capture and finalizes the recording.

```sh
MOCK=true python runner.py --prompt "red mug" --video /path/to/clip.mp4
MOCK=true python runner.py --prompt "red mug" --live 0 --out out/live
```

To use a VLM, copy [.env.example](.env.example) to `.env` in this directory, fill in `VISION_API_KEY`, the full OpenAI-compatible chat-completions endpoint in `VISION_API_URL`, and its model ID in `VISION_MODEL`. Set `MOCK=false` and omit the `MOCK=true` shell prefix. Exported environment variables override the file. Missing credentials or `MOCK=true` selects the offline palette. [Grounder](grounder/adapter.py)

## Frame API

```python
from grounder.adapter import VisionGrounder
from runner.runner import VisionPipeline

with VisionGrounder() as grounder:
    pipeline = VisionPipeline(grounder)
    # frames yields (BGR uint8 image, timestamp in milliseconds).
    for frame, timestamp_ms in frames:
        result = pipeline.process_frame(frame, timestamp_ms, "red mug")
        mask = result.mask
```

Create one pipeline per stream. It requests hints for the initial prompt, for a changed prompt, and once on entry to each LOST episode. The frame loop polls without waiting. It retains the last successful same-prompt hints during refresh and clears them on a prompt change. The video reader runs as fast as processing allows, so a very short file can finish while the first provider request is pending.

The local engine accepts the same BGR frame, a timestamp and a `Hints` object directly. It unions the HSV ranges, applies 3×3 elliptical opening and closing, then selects the largest 8-connected foreground component. The default acceptance thresholds are 64 pixels and a maximum centroid jump of 120 working pixels. The first miss or rejected jump emits an empty mask and `REACQUIRING`. The tenth consecutive miss emits `LOST` and clears the position gate, allowing recovery anywhere on the next valid frame. Configure the thresholds with `SegmenterTracker(min_area_px=64, lost_after=10, max_jump_px=120)`. [Engine](segmenter_tracker/engine.py)

## Output

The default output directory is `candidate/vision/out/`. Use `--out` to keep separate recordings. Each run replaces the JSONL and MP4 in its selected directory.

- [tracks.jsonl](out/tracks.jsonl) contains one row per captured frame. `frame_idx` starts at zero. File timestamps use media time, with an FPS-based fallback. Live timestamps use elapsed monotonic time.
- Coordinates and area refer to the **640×480 working image**. Inputs of other aspect ratios are stretched to that resolution. The bounding box is `[x, y, width, height]`. Normalized centroid coordinates divide by width minus one and height minus one. The principal-axis angle is measured in degrees from image +X toward +Y, modulo 180°. `velocity_px` is the centroid delta per consecutive accepted frame, zero after a gap. Rejected masks have zero geometry.
- `vlm_sync_age_ms` is wall-clock age since the last successful grounding for this prompt, or JSON `null` before the first success. `fps_instant` reports local frame-processing speed. The binary mask is available in memory as a uint8 array with values 0 and 255.
- [annotated.mp4](out/annotated.mp4) displays the translucent mask, contour, centroid crosshair, orientation arrow, status and FPS. The included sample is a synthetic red rectangle that moves, rotates, disappears for 30 frames and returns.

## Verification and benchmark

The suite checks analytic rotated-rectangle geometry, denoising and component selection, state transitions, displacement gating, grounding refreshes, chronological JSONL and decodable overlays. The live-mode test uses a file-backed capture. A physical webcam and credentialed provider call remain demo-time checks. [Pipeline tests](tests/test_pipeline.py)

| CPU benchmark | Measurement |
| --- | ---: |
| Frames / working size | 300 / 640×480 BGR |
| Mean frame API wall time | 1.219 ms |
| p95 frame API wall time | 1.395 ms |
| Sustained frame API throughput | 817.4 FPS |
| Separate 300-frame video run, including decoding, overlays and both outputs | 270.2 FPS |
| Demo-machine rerun (i5-11400H, 300 frames) | 1.290 ms mean · 1.545 ms p95 · 771.4 FPS |

Measured on the project machine with an Intel Core i5-11400H, Python 3.12, OpenCV 4.14.0 and NumPy 2.5.5. The frame API benchmark uses prebuilt moving synthetic frames with warm mock grounding. It asserts p95 ≤66 ms and throughput ≥15 FPS. Run the test command above to measure a different evaluator machine.

The segmentation rule uses color and largest-component selection. An uncolored target with no inferred ranges yields an empty mask. A larger object of the same color can win the selection, and lighting changes can take the target outside its HSV range. Shape hints are retained for future disambiguation. [Engineering answers](../notes/level-03-answers.md)
