import asyncio
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from grounder.adapter import VisionGrounder


class GrounderTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.env = Path(self.enterContext(tempfile.TemporaryDirectory())) / ".env"

    def live_transport(self, handler):
        self.env.write_text(
            "VISION_API_KEY=test-key\nVISION_MODEL=file-model\n"
            "VISION_API_URL=https://grounder.test/v1/chat/completions\n"
        )
        os.environ["VISION_MODEL"] = "environment-model"
        client_class = httpx.AsyncClient
        self.enterContext(patch(
            "grounder.adapter.httpx.AsyncClient",
            side_effect=lambda **kw: client_class(transport=httpx.MockTransport(handler), **kw),
        ))

    def wait_result(self, grounder):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            result = grounder.poll()
            if result is not None:
                return result
            time.sleep(0.002)
        self.fail("Worker failed to publish a result")

    def test_offline_modes_and_unknown_prompt(self):
        for config in ["", "MOCK=true\nVISION_API_KEY=test-key\n"]:
            with self.subTest(config=config):
                self.env.write_text(config)
                with patch("grounder.adapter.httpx.AsyncClient") as client, VisionGrounder(self.env) as worker:
                    worker.request("the red mug near the blue box")
                    result = self.wait_result(worker)
                    self.assertEqual(result.source, "mock")
                    self.assertEqual(result.hints.colors, ("red",))
                    self.assertEqual(result.hints.shape, "cylindrical")
                    self.assertEqual(len(result.hints.hsv_ranges), 2)
                    worker.request("someone holding a backpack")
                    self.assertEqual(self.wait_result(worker).hints.hsv_ranges, ())
                    client.assert_not_called()
                with self.assertRaises(RuntimeError):
                    worker.request("another mug")

    def test_slow_api_keeps_frame_loop_free_and_latest_prompt_wins(self):
        started, release = threading.Event(), threading.Event()
        seen = []
        main_thread = threading.get_ident()

        async def handler(request):
            self.assertNotEqual(threading.get_ident(), main_thread)
            payload = json.loads(request.content)
            seen.append(payload["messages"][-1]["content"])
            self.assertEqual(payload["model"], "environment-model")
            self.assertEqual(request.headers["Authorization"], "Bearer test-key")
            self.assertEqual(str(request.url), "https://grounder.test/v1/chat/completions")
            if len(seen) == 1:
                started.set()
                async with asyncio.timeout(2):
                    while not release.is_set():
                        await asyncio.sleep(0.005)
            hints = {"colors": ["green"], "hsv_ranges": [[[36, 50, 40], [85, 255, 255]]], "shape": "round"}
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(hints)}}]})

        self.live_transport(handler)
        with VisionGrounder(self.env) as worker:
            worker.request("old target")
            try:
                self.assertTrue(started.wait(2))
                for _ in range(100):
                    worker.request("old target")
                    self.assertIsNone(worker.poll())
                worker.request("superseded target")
                worker.request("green ball")
                self.assertIsNone(worker.poll())
            finally:
                release.set()
            result = self.wait_result(worker)
            self.assertEqual((result.description, result.source, result.error), ("green ball", "api", None))
            self.assertEqual(result.hints.hsv_ranges, (((36, 50, 40), (85, 255, 255)),))
        self.assertEqual(seen, ["old target", "green ball"])

    def test_bad_responses_and_refresh(self):
        bad_hsv = '{"colors":["red"],"hsv_ranges":[[[0,0,0],[180,255,255]]],"shape":""}'
        valid = '{"colors":[],"hsv_ranges":[],"shape":"elongated"}'
        responses = iter([httpx.Response(429), "bogus", bad_hsv, valid])

        async def handler(request):
            response = next(responses)
            if isinstance(response, httpx.Response):
                return response
            return httpx.Response(200, json={"choices": [{"message": {"content": response}}]})

        self.live_transport(handler)
        with VisionGrounder(self.env) as worker:
            worker.request("the wrench")
            result = self.wait_result(worker)
            for expected in ["HTTP 429", "invalid hints", "invalid hints"]:
                self.assertIn(expected, result.error)
                self.assertIsNone(result.hints)
                old = result
                worker.request("the wrench", refresh=True)
                deadline = time.monotonic() + 2
                while result is old and time.monotonic() < deadline:
                    result = worker.poll()
                    time.sleep(0.002)
                self.assertIsNot(result, old)
            self.assertEqual(result.hints.shape, "elongated")

    def test_live_configuration_requires_model_and_url(self):
        self.env.write_text("VISION_API_KEY=test-key\n")
        with self.assertRaisesRegex(ValueError, "VISION_API_URL and VISION_MODEL"):
            VisionGrounder(self.env)
