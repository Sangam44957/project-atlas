# Level 3 engineering answers

## 1. Hybrid architecture and sampling rate

One background thread handles the async VLM request. The shared frame API polls the grounder and segments each frame locally using the last successful hints for the current prompt. Across 300 synthetic 640×480 BGR frames on an Intel Core i5-11400H, it sustained **817.4 FPS**, with **1.219 ms mean** and **1.395 ms p95** processing latency. A separate synthetic-file run including decoding, drawing, JSONL and MP4 output processed 300 frames at **270.2 FPS**. [Benchmark and scope](../vision/README.md#verification-and-benchmark)

## 2. Mask image processing

The engine unions HSV ranges, applies 3×3 elliptical opening and closing, and keeps the largest 8-connected component above the area threshold. From its pixels it measures area, centroid, normalized centroid, tight bounding box and principal-axis orientation using central moments. An independently rasterized 154×72 rectangle rotated 28° passed the centroid (<2 px), area (<1%) and angle (<3°) checks even after adding a pinhole, isolated noise and a smaller distractor. [Engine](../vision/segmenter_tracker/engine.py) · [Geometry test](../vision/tests/test_pipeline.py)

## 3. Failure and re-acquisition

A missing or undersized component, or a centroid jump over 120 working pixels, immediately produces a zero mask and zero geometry. The first miss enters REACQUIRING and ten consecutive misses enter LOST, clear the previous centroid and request fresh grounding once. A valid component restores TRACKING, with zero displacement across the gap. In the 300-frame recording, frame 120 was the first empty frame, frame 129 reached LOST and frame 150 tracked the returning target. [Per-frame recording](../vision/out/tracks.jsonl)

## 4. Live API readiness and limitations

From `candidate/vision/`, install the requirements and copy `.env.example` to `.env`. Supply the full OpenAI-compatible `VISION_API_URL`, `VISION_MODEL` and `VISION_API_KEY` and set `MOCK=false`. Run `python runner.py --prompt "red mug" --live 0` for a webcam or replace `--live 0` with `--video clip.mp4`. The largest same-colored distractor can be mistaken for the target, especially after loss clears the centroid gate. Verification used offline and simulated API responses and a file-backed live source. [Setup and outputs](../vision/README.md)
