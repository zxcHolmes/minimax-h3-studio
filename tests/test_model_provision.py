"""Model admission and resumable transfers through the HTTP API without a GPU."""

import asyncio
import io
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import re
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from aiohttp import FormData
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image

from api_support import APIAppTestCase, server
from audio_catalog import RUNTIME_NAME
from model_provision import BUNDLES, ModelManager, VIDEO_KEYS, job_bundle
from prepare_models import asset_urls
from server_settings import ServerSettings


WEIGHT = b"x" * (8 << 20)


class WeightSource(BaseHTTPRequestHandler):
    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Length", str(len(WEIGHT)))
        self.end_headers()

    def do_GET(self):
        offset = int(re.match(r"bytes=(\d+)-", self.headers.get("Range", "bytes=0-"))[1])
        self.server.offsets.append(offset)
        self.send_response(206 if offset else 200)
        if offset:
            self.send_header("Content-Range", f"bytes {offset}-{len(WEIGHT) - 1}/{len(WEIGHT)}")
        self.send_header("Content-Length", str(len(WEIGHT) - offset))
        self.end_headers()
        limit = len(WEIGHT)
        if self.server.fail_once:
            self.server.fail_once = False
            limit = 2 << 20
        try:
            for start in range(offset, limit, 1 << 18):
                self.wfile.write(WEIGHT[start:start + (1 << 18)])
                time.sleep(0.02)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *_args):
        pass


class ModelProvisionTest(APIAppTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.settings = ServerSettings(comfyui=root / "ComfyUI", data=root / "data", web_dist=root / "web")
        self.manager = ModelManager(self.settings)
        self.source = ThreadingHTTPServer(("127.0.0.1", 0), WeightSource)
        self.source.offsets = []
        self.source.fail_once = False
        threading.Thread(target=self.source.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{self.source.server_port}/weight"
        for module in ("prepare_models", "model_provision"):
            mock = patch(f"{module}.asset_urls", return_value=[url])
            selector = mock.start()
            if module == "prepare_models":
                self.fetch_urls = selector
            self.addCleanup(mock.stop)
        app = server.make_app(
            self.settings, engine=SimpleNamespace(), start_worker=False, model_manager=self.manager,
        )
        self.store, self.worker = app["store"], app["worker"]
        self.worker.state = "ready"
        self.client = TestClient(TestServer(app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await super().asyncTearDown()
        await asyncio.to_thread(self.source.shutdown)
        self.source.server_close()

    def put(self, key, *, leave_first_missing=False):
        rows = self.manager.view(key, probe=False)["files"]
        for row in rows[int(leave_first_missing):]:
            path = Path(row["location"])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"installed")
        return Path(rows[0]["location"])

    async def wait_for(self, key, condition):
        for _ in range(80):
            response = await self.client.get(f"/api/models/{key}")
            info = await response.json()
            if condition(info):
                return info
            await asyncio.sleep(0.05)
        self.fail(f"model state did not change: {info}")

    async def test_download_urls_match_selected_source(self):
        for query, host in (("", "hf-mirror.com"), ("?source=huggingface", "huggingface.co")):
            with patch("model_provision.asset_urls", asset_urls):
                response = await self.client.get(f"/api/models/qwen3_tts_design{query}")
            self.assertEqual(response.status, 200)
            weights, = (await response.json())["files"]
            self.assertTrue(weights["download_url"].startswith(f"https://{host}/"))
            self.assertIn("/resolve/main/", weights["download_url"])

            response = await self.client.get(f"/api/models/soulx-singer-svc{query}")
            first = (await response.json())["files"][0]
            self.assertRegex(first["download_url"], rf"^https://{re.escape(host)}/Soul-AILab/SoulX-Singer/resolve/[a-f0-9]{{40}}/model-svc\.pt$")

    async def test_music_models_use_their_own_weights_and_duration_limits(self):
        self.put("minimax-music-3")
        model = "ace-music-v1-flash"
        music = {"kind": "music", "prompt": "A jazz instrumental", "duration": "600"}
        response = await self.client.post("/api/jobs", data=music)
        self.assertEqual(response.status, 400)
        response = await self.client.post("/api/jobs", data={**music, "audio_model": model})
        self.assertEqual(response.status, 409)
        self.assertEqual((await response.json())["model_id"], model)
        self.assertEqual(self.store.count(), 0)

        checkpoint = self.put(model)
        self.assertEqual(checkpoint.parent.name, "checkpoints")
        response = await self.client.post("/api/jobs", data={**music, "audio_model": model})
        self.assertEqual(response.status, 201)
        job = await response.json()
        self.assertEqual(job["audio_model"], model)
        self.assertEqual(job["models"]["unet"], checkpoint.name)
        self.assertEqual(job["models"]["sampler"], "ab3")

        response = await self.client.post("/api/jobs", data={**music, "audio_model": model, "lyrics": "a" * 4096})
        self.assertEqual(response.status, 400)
        self.assertEqual(self.store.count(), 1)
        legacy = self.store.create(mode="t2m", prompt="A saved song")
        response = await self.client.get(f"/api/jobs/{legacy['id']}")
        self.assertEqual((await response.json())["audio_model"], "minimax-music-3")

    async def test_trellis_reuses_pixal_dependencies_and_requires_its_own_variant(self):
        self.put("pixal3d")
        self.put("trellis2-int8", leave_first_missing=True)
        for key, model_file in (
            ("trellis2-int8", "trellis_2_int8_convrot.safetensors"),
            ("trellis2-bf16", "trellis_2_bf16.safetensors"),
        ):
            info = self.manager.view(key, probe=False)
            self.assertEqual([row["name"] for row in info["files"] if not row["ready"]], [model_file])
            response = await self.client.post("/api/jobs", data=self.form(mesh_model=key))
            self.assertEqual(response.status, 409)
            self.assertEqual((await response.json())["models_url"], f"/models#{key}")
        self.assertEqual(list(self.settings.uploads.iterdir()), [])

        self.put("trellis2-int8")
        self.assertEqual(self.manager.view("trellis2-bf16", probe=False)["status"], "missing")
        response = await self.client.post("/api/jobs", data=self.form(mesh_model="trellis2-int8"))
        self.assertEqual(response.status, 201, await response.text())
        job = await response.json()
        self.assertEqual(job["mode"], "i23d")
        self.assertEqual(job["mesh_model"], "trellis2-int8")
        self.assertEqual(job["mesh_options"]["mesh_model"], "trellis2-int8")
        self.assertEqual(job["models"]["unet"], "trellis_2_int8_convrot.safetensors")

    async def test_vision_admission_results_and_deletion(self):
        def form(task="segmentation"):
            fields = FormData()
            fields.add_field("kind", "vision")
            fields.add_field("vision_task", task)
            fields.add_field("prompt", "the cup on the left")
            png = io.BytesIO()
            Image.new("RGB", (64, 32)).save(png, format="PNG")
            fields.add_field("image", png.getvalue(), filename="cups.png", content_type="image/png")
            return fields

        missing = await self.client.post("/api/jobs", data=form())
        self.assertEqual(missing.status, 409)
        self.assertEqual((await missing.json())["models_url"], "/models#wevisone-vl-2b")
        self.assertEqual(list(self.settings.uploads.iterdir()), [])
        self.put("wevisone-vl-2b")
        invalid = await self.client.post("/api/jobs", data=form("unsupported"))
        self.assertEqual(invalid.status, 400)
        response = await self.client.post("/api/jobs", data=form())
        self.assertEqual(response.status, 201)
        job = await response.json()
        self.assertEqual((job["mode"], job["preset"], job["image_model"]), ("vision", "segmentation", "wevisone-vl-2b"))
        self.assertEqual((job["width"], job["height"]), (64, 32))
        self.worker.engine.analyze_image = lambda **kw: {
            "vision": {"json": "objects.json", "mask": "mask-1.png", "picture": "object-1.png",
                       "objects": [{"id": 1, "mask": "mask-1.png", "picture": "object-1.png"}]},
        }
        self.worker._run_one(job["id"])
        output = self.settings.pictures / "vision" / job["id"]
        output.mkdir(parents=True)
        for name in ("objects.json", "mask-1.png", "object-1.png"):
            (output / name).touch()
        response = await self.client.get("/api/jobs?kind=vision")
        finished, = await response.json()
        prefix = f"/files/pictures/vision/{job['id']}/"
        self.assertEqual(finished["picture_url"], prefix + "object-1.png")
        self.assertEqual(finished["vision"]["objects"][0]["mask_url"], prefix + "mask-1.png")
        self.assertEqual(finished["vision"]["json_url"], prefix + "objects.json")
        deleted = await self.client.delete(f"/api/jobs/{job['id']}")
        self.assertEqual(deleted.status, 200)
        self.assertFalse(output.exists())
        self.assertFalse((self.settings.uploads / job["image"]).exists())

    async def test_storage_counts_shared_files_and_partial_allocations_once(self):
        shared = self.put("video-fasth3-v2")
        alias = self.put("moss", leave_first_missing=True)
        alias.hardlink_to(shared)
        model, = self.manager.view("qwen3_tts_design", probe=False)["files"]
        archive = self.manager.audio_root / "packages" / RUNTIME_NAME
        archive.parent.mkdir(parents=True)
        archive.write_bytes(b"runtime package")
        partial = Path(model["location"] + ".part")
        partial.parent.mkdir(parents=True)
        with partial.open("wb") as output:
            output.seek(8 << 20)
            output.write(b"partial")

        expected_paths = [
            Path(file["location"])
            for key in ("video-fasth3-v2", "moss")
            for file in self.manager.view(key, probe=False)["files"]
            if file["location"] != str(alias)
        ]
        response = await self.client.get("/api/models?storage=1")
        self.assertEqual(response.status, 200)
        storage = (await response.json())["storage"]
        self.assertEqual(storage, {
            "installed_bytes": sum(path.stat().st_blocks * 512 for path in expected_paths),
            "partial_bytes": partial.stat().st_blocks * 512,
        })

    async def test_reject_then_explicitly_download_resume_and_submit(self):
        self.put("video-fasth3-v2")
        missing = self.put("moss", leave_first_missing=True)
        response = await self.client.get("/api/models")
        self.assertEqual(response.status, 200)
        await self.wait_for("moss", lambda view: view["files"][0]["size"] == len(WEIGHT))

        response = await self.client.post("/api/jobs", data={"kind": "image", "prompt": "Moon"})
        self.assertEqual(response.status, 409)
        self.assertEqual((await response.json())["models_url"], "/models#moss")
        self.assertEqual(self.store.queued_ids(), [])
        self.assertEqual(self.source.offsets, [])

        # Missing checkpoints also reject upload-based jobs before keeping their input.
        image = io.BytesIO()
        Image.new("RGB", (32, 32)).save(image, format="PNG")
        form = FormData()
        form.add_field("kind", "image")
        form.add_field("image_model", "flux-klein-4b")
        form.add_field("prompt", "Make the sky blue")
        form.add_field("image", image.getvalue(), filename="sky.png", content_type="image/png")
        response = await self.client.post("/api/jobs", data=form)
        self.assertEqual(response.status, 409)
        self.assertEqual(list(self.settings.uploads.iterdir()), [])

        invalid = await self.client.post("/api/models/moss/prepare?source=other")
        self.assertEqual(invalid.status, 400)
        response = await self.client.post("/api/models/moss/prepare")
        self.assertEqual(response.status, 202)
        self.assertEqual((await response.json())["source"], "hf-mirror")
        await self.wait_for("moss", lambda view: 0 < view["files"][0]["downloaded"] < len(WEIGHT))
        response = await self.client.post("/api/jobs", data={"prompt": "Clouds", "lora": "fasth3-v2"})
        self.assertEqual(response.status, 201)
        self.assertEqual(self.store.queued_ids(), [(await response.json())["id"]])
        self.assertFalse(missing.exists())

        await self.client.post("/api/models/moss/pause")
        paused = await self.wait_for("moss", lambda view: view["status"] == "paused")
        offset = paused["files"][0]["downloaded"]
        self.assertGreater(offset, 0)
        self.assertLess(offset, len(WEIGHT))
        self.assertFalse(missing.exists())
        response = await self.client.post("/api/models/moss/prepare?source=huggingface")
        self.assertEqual(response.status, 202)
        self.assertEqual((await response.json())["source"], "huggingface")
        ready = await self.wait_for("moss", lambda view: view["status"] == "ready")
        self.assertEqual(ready["files"][0]["location"], str(missing))
        self.assertEqual(ready["files"][0]["size"], len(WEIGHT))
        self.assertEqual(self.source.offsets, [0, offset])
        self.assertEqual([call.kwargs["hf_endpoint"] for call in self.fetch_urls.call_args_list],
                         ["https://hf-mirror.com", "https://huggingface.co"])
        self.assertEqual(missing.read_bytes(), WEIGHT)
        response = await self.client.post("/api/jobs", data={"kind": "image", "prompt": "Moon"})
        self.assertEqual(response.status, 201)


    async def test_retry_uses_partial_after_connection_loss(self):
        self.put("moss", leave_first_missing=True)
        self.source.fail_once = True
        await self.client.post("/api/models/moss/prepare")
        failed = await self.wait_for("moss", lambda view: view["status"] == "failed")
        offset = failed["files"][0]["downloaded"]
        self.assertEqual(offset, 2 << 20)
        await self.client.post("/api/models/moss/prepare")
        await self.wait_for("moss", lambda view: view["status"] == "ready")
        self.assertEqual(self.source.offsets, [0, offset])


def test_selected_variants_use_only_their_own_dependencies():
    assert VIDEO_KEYS["larryvrh-v4"] == VIDEO_KEYS["larryvrh-v4-sparse"]
    fast = {asset[4] for asset in BUNDLES[VIDEO_KEYS["fasth3-v2"]].assets}
    turbo = {asset[4] for asset in BUNDLES[VIDEO_KEYS["larryvrh-v4"]].assets}
    assert len(fast & turbo) == 3
    clone = job_bundle({"mode": "tts", "audio_model": "qwen3_tts", "audio_options": {"speech_mode": "clone"}})
    assert clone == "qwen3_tts_clone"
    assert BUNDLES[clone].requires_audio_runtime
    assert len(BUNDLES[clone].assets) == 1
    assert "base" in BUNDLES[clone].assets[0][4]
