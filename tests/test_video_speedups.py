"""Tests for Sol-H3-VAE provisioning, encoding cache, and ref video resolution scaling."""

from collections import OrderedDict
from contextlib import nullcontext
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock

from aiohttp.test_utils import TestClient, TestServer
import app as server
from server_settings import ServerSettings
from model_catalog import (
    DEFAULT_VIDEO_VAE,
    RESOLUTIONS,
    SOL_VIDEO_VAE,
    SOL_VIDEO_VAE_SHA256,
    SOL_VIDEO_VAE_SIZE,
    VIDEO_VAE,
    model_info,
    ref_video_area,
    video_vae_file,
)
from model_provision import BUNDLES, KNOWN_SIZES, ModelManager
from pipelines import video as video_pipeline
from prepare_models import CHECKSUMS


class FakeTensor:
    """Minimal stand-in for torch.Tensor without importing torch."""

    def __init__(self, data, device="cuda"):
        self.data = list(data)
        self.device = device
        self.shape = (len(self.data),)

    def detach(self):
        return self

    def cpu(self):
        return FakeTensor(self.data, device="cpu")

    def clone(self):
        return FakeTensor(self.data, device=self.device)

    def __getitem__(self, idx):
        return self.data[idx]


class FakeEngine:
    def __init__(self):
        self.clip = None
        self.vae = None
        self.vae_file = None
        self.audio_vae = None
        self.unet = None
        self.base = None
        self._cancel = False
        self._video_cond_cache = OrderedDict()
        self.calls = []
        self.mm = types.SimpleNamespace(
            InterruptProcessingException=type("InterruptProcessingException", (Exception,), {}),
            interrupt_current_processing=lambda _flag: None,
        )
        self.utils = types.SimpleNamespace(set_progress_bar_global_hook=lambda _hook: None)
        self.nodes = types.SimpleNamespace(
            VAEDecode=lambda: types.SimpleNamespace(
                decode=lambda vae, samples: self._vae_decode(vae, samples)
            )
        )
        self._piflow = types.SimpleNamespace(
            DWDDecode=lambda: types.SimpleNamespace(
                decode=lambda samples: self._dwd_decode(samples)
            )
        )
        self.n = {
            "EmptyLatentAV": types.SimpleNamespace(
                execute=self._empty_latent,
            ),
            "ImageToVideo": types.SimpleNamespace(
                execute=self._i2v,
            ),
            "ReferenceToVideo": types.SimpleNamespace(
                execute=self._r2v,
            ),
            "AddGuide": types.SimpleNamespace(
                execute=self._add_guide,
            ),
            "BasicGuider": types.SimpleNamespace(
                execute=lambda model, cond: ({"model": model, "cond": cond},)
            ),
            "RandomNoise": types.SimpleNamespace(execute=lambda seed: (seed,)),
            "SamplerCustomAdvanced": types.SimpleNamespace(
                execute=self._sample,
            ),
            "VAEDecodeAudio": types.SimpleNamespace(execute=lambda vae, samples: (None,)),
            "BasicScheduler": types.SimpleNamespace(execute=lambda *args: ([1.0, 0.0],)),
        }

    def _load_video_components(self, video_vae=None):
        self.clip = "clip"
        self.vae_file = video_vae_file(video_vae)
        self.vae = f"vae:{self.vae_file}"
        self.audio_vae = "audio_vae"
        self.calls.append(("load_components", self.vae_file))

    def _use_base(self, lora):
        from model_catalog import unet_file

        self.unet = unet_file(lora)
        self.base = f"base:{self.unet}"
        return True

    def _lora_model(self, lora, strength):
        return (f"model:{lora}:{strength}", [1.0, 0.0], "sampler")

    def _check(self):
        return None

    def _after_node(self):
        return None

    def _ref_video(self, path, width, height, frames, max_area=None):
        self.calls.append(("ref_video", Path(path).name, max_area))
        return FakeTensor([0]), None

    def _audio_clip(self, path, start, duration):
        self.calls.append(("audio_clip", Path(path).name, start))
        return {"waveform": FakeTensor([0]), "sample_rate": 32000}

    def _save_video(self, images, fps, audio, path):
        Path(path).write_bytes(b"mp4")

    def _save_thumb(self, frame, path):
        Path(path).write_bytes(b"jpg")

    def _piflow_nodes(self):
        return self._piflow

    def _vae_decode(self, vae, samples):
        self.calls.append(("vae_decode", vae))
        return (FakeTensor([1, 2, 3, 4, 5]),)

    def _dwd_decode(self, samples):
        self.calls.append(("dwd_decode",))
        return (FakeTensor([1, 2, 3, 4, 5]),)

    def _empty_latent(self, *, width, height, length):
        self.calls.append(("empty_latent", width, height, length))
        return ({"samples": (width, height, length), "fresh": True},)

    def _i2v(self, **kwargs):
        self.calls.append(("i2v", kwargs["prompt"]))
        cond = [(FakeTensor([1.0, 2.0]), {"minimax_keyframes": [{"latent": FakeTensor([3.0])}]})]
        return (cond, {"samples": "i2v_latent"})

    def _r2v(self, **kwargs):
        self.calls.append(("r2v", kwargs["prompt"], len(kwargs["ref_videos"])))
        cond = [(FakeTensor([4.0, 5.0]), {"minimax_refs": [{"latent": FakeTensor([6.0])}]})]
        return (cond, {"samples": "r2v_latent"})

    def _add_guide(self, *, positive, **kwargs):
        self.calls.append(("add_guide", kwargs["frame_idx"]))
        positive[0][1]["guide"] = FakeTensor([9.0])
        return (positive,)

    def _sample(self, noise, guider, ksampler, sigmas, latent):
        # Mutate conditioning to verify the cached copy is isolated.
        guider["cond"][0][0].data[0] = -999.0
        guider["cond"][0][1]["mutated"] = True
        return (latent,)


class CatalogAndScalingTests(unittest.TestCase):
    def test_sol_vae_registered_with_checksum_and_size(self):
        self.assertIn("video-sol-vae", BUNDLES)
        bundle = BUNDLES["video-sol-vae"]
        self.assertEqual(bundle.category, "Video")
        self.assertEqual([asset[4] for asset in bundle.assets], [SOL_VIDEO_VAE])
        self.assertEqual(CHECKSUMS[SOL_VIDEO_VAE], SOL_VIDEO_VAE_SHA256)
        self.assertEqual(KNOWN_SIZES[SOL_VIDEO_VAE], SOL_VIDEO_VAE_SIZE)
        self.assertEqual(video_vae_file(None), VIDEO_VAE)
        self.assertEqual(video_vae_file("sol"), SOL_VIDEO_VAE)
        self.assertEqual(model_info("larryvrh-v4-sparse", video_vae="sol")["vae"], SOL_VIDEO_VAE)
        self.assertIn("video-pih3-1.5-2step-dwd", BUNDLES)
        self.assertIn("video-pih3-1.5-4step-dwd", BUNDLES)
        self.assertTrue(BUNDLES["video-pih3-1.5-2step-dwd"].requires_piflow)
        self.assertEqual(model_info("pih3-1.5-2step-dwd-sparse")["vae"], "DWD")
        self.assertTrue(model_info("pih3-1.5-2step-dwd-sparse")["dwd"])

    def test_ref_video_area_never_exceeds_output_area(self):
        self.assertEqual(ref_video_area(1344, 768, "match"), 1344 * 768)
        self.assertEqual(ref_video_area(1344, 768, "544p"), RESOLUTIONS["544p"])
        self.assertEqual(ref_video_area(1344, 768, "384p"), 672 * 384)
        self.assertEqual(ref_video_area(960, 544, "544p"), RESOLUTIONS["544p"])
        self.assertEqual(ref_video_area(960, 544, "384p"), 672 * 384)


class VideoSpeedupApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        comfyui = root / "comfyui"
        (comfyui / "models").mkdir(parents=True)
        self.settings = ServerSettings(
            comfyui=comfyui,
            data=root / "data",
            web_dist=root / "web",
        )
        self.models = ModelManager(self.settings)
        app = server.make_app(
            self.settings,
            engine=types.SimpleNamespace(),
            start_worker=False,
            model_manager=self.models,
        )
        self.store, self.worker = app["store"], app["worker"]
        self.worker.state = "ready"
        self.client = TestClient(TestServer(app))
        await self.client.start_server()

    async def asyncTearDown(self):
        self.models.close()
        await self.client.close()
        self.store._db.close()
        self.temp.cleanup()

    def _install_bundle(self, key):
        bundle = BUNDLES[key]
        for asset in bundle.assets:
            path = self.settings.comfyui / "models" / asset[3] / asset[4]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"ok")
        if bundle.requires_turbo:
            (self.settings.comfyui / "custom_nodes" / "ComfyUI-MiniMax-H3-Turbo").mkdir(
                parents=True, exist_ok=True
            )
        if bundle.requires_piflow:
            (self.settings.comfyui / "custom_nodes" / "ComfyUI-piFlow").mkdir(
                parents=True, exist_ok=True
            )

    async def test_presets_and_sol_vae_provisioning(self):
        self._install_bundle("video-larryvrh-v4")
        presets = (await (await self.client.get("/api/presets")).json())["data"]
        self.assertEqual([v["id"] for v in presets["video_vaes"]], ["standard", "sol"])
        self.assertFalse(presets["sol_vae_ready"])
        self.assertEqual([r["id"] for r in presets["ref_video_resolutions"]], ["match", "544p", "384p"])

        # Standard VAE works without Sol-H3-VAE installed.
        res = await self.client.post("/api/jobs", data={"prompt": "A cat walking"})
        self.assertEqual(res.status, 200)
        body = await res.json()
        self.assertIs(body["success"], True)
        job = body["data"]
        self.assertIsNone(job["video_vae"])
        self.assertEqual(job["models"]["vae"], VIDEO_VAE)

        # Sol-H3-VAE returns success=False until downloaded.
        res = await self.client.post(
            "/api/jobs", data={"prompt": "A cat walking", "video_vae": "sol"}
        )
        self.assertEqual(res.status, 200)
        body = await res.json()
        self.assertIs(body["success"], False)
        self.assertEqual(body["data"]["model_id"], "video-sol-vae")
        self.assertEqual(body["data"]["models_url"], "/models#video-sol-vae")

        # Once installed, presets report ready and submission succeeds.
        self._install_bundle("video-sol-vae")
        presets = (await (await self.client.get("/api/presets")).json())["data"]
        self.assertTrue(presets["sol_vae_ready"])

        res = await self.client.post(
            "/api/jobs", data={"prompt": "A cat walking", "video_vae": "sol"}
        )
        self.assertEqual(res.status, 200)
        job = (await res.json())["data"]
        self.assertEqual(job["video_vae"], "sol")
        self.assertEqual(job["models"]["vae"], SOL_VIDEO_VAE)

    async def test_validation_for_video_vae_and_ref_video_resolution(self):
        self._install_bundle("video-larryvrh-v4")
        self._install_bundle("video-pika-flex-ref2va")

        res = await self.client.post(
            "/api/jobs", data={"prompt": "Test", "video_vae": "unknown"}
        )
        self.assertEqual(res.status, 200)
        self.assertIs((await res.json())["success"], False)

        res = await self.client.post(
            "/api/jobs", data={"prompt": "Test", "ref_video_resolution": "1080p"}
        )
        self.assertEqual(res.status, 200)
        self.assertIs((await res.json())["success"], False)

        # Stored for ref2va jobs, omitted for fl2va jobs.
        res = await self.client.post(
            "/api/jobs",
            data={
                "prompt": "Ref test",
                "lora": "pika-flex-ref2va-sparse-all",
                "ref_video_resolution": "384p",
            },
        )
        self.assertEqual(res.status, 200)
        self.assertEqual((await res.json())["data"]["ref_video_resolution"], "384p")

        res = await self.client.post(
            "/api/jobs", data={"prompt": "T2V test", "ref_video_resolution": "384p"}
        )
        self.assertEqual(res.status, 200)
        self.assertIsNone((await res.json())["data"]["ref_video_resolution"])

        # pi-H3 DWD skips video VAE decoder and does not require Sol-H3-VAE even if sent.
        self._install_bundle("video-pih3-1.5-2step-dwd")
        res = await self.client.post(
            "/api/jobs",
            data={
                "prompt": "pi-H3 test",
                "lora": "pih3-1.5-2step-dwd-sparse",
                "video_vae": "sol",
            },
        )
        self.assertEqual(res.status, 200)
        job = (await res.json())["data"]
        self.assertIsNone(job["video_vae"])
        self.assertEqual(job["models"]["vae"], "DWD")
        self.assertTrue(job["models"]["dwd"])


class VideoEncodingCacheTests(unittest.TestCase):
    def _run_generate(self, engine, tmpdir, **overrides):
        fake_torch = types.SimpleNamespace(inference_mode=nullcontext)
        params = dict(
            lora="pika-flex-ref2va-sparse-all",
            prompt="A dancer on stage",
            width=1344,
            height=768,
            duration=5,
            seed=1,
            video_vae=DEFAULT_VIDEO_VAE,
            ref_video_resolution="match",
            video_path=tmpdir / "out.mp4",
            thumb_path=tmpdir / "out.jpg",
            on_progress=lambda _stage, _frac: None,
        )
        params.update(overrides)
        with mock.patch.dict(sys.modules, {"torch": fake_torch}):
            return video_pipeline.generate(engine, **params)

    def test_cond_cache_hits_across_reuploads_and_isolates_mutations(self):
        engine = FakeEngine()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ref1 = root / "upload_a.mp4"
            ref2 = root / "upload_b.mp4"
            ref1.write_bytes(b"same-video-bytes")
            ref2.write_bytes(b"same-video-bytes")

            # First run: cache miss, scales ref video to 544p.
            r1 = self._run_generate(
                engine, root, seed=10, ref_video_paths=[ref1], ref_video_resolution="544p"
            )
            self.assertNotIn("encoding_cached", r1)
            self.assertIn(("ref_video", "upload_a.mp4", RESOLUTIONS["544p"]), engine.calls)
            self.assertIn(("r2v", "A dancer on stage", 1), engine.calls)

            # Second run: new seed + different upload path with identical bytes -> cache hit!
            engine.calls.clear()
            r2 = self._run_generate(
                engine, root, seed=20, ref_video_paths=[ref2], ref_video_resolution="544p"
            )
            self.assertTrue(r2["encoding_cached"])
            self.assertFalse(any(c[0] in ("r2v", "ref_video") for c in engine.calls))
            self.assertIn(("empty_latent", 1344, 768, 124), engine.calls)
            # Cached entry stayed unmodified on CPU despite sampler mutating its copy.
            cached_cond = next(iter(engine._video_cond_cache.values()))
            self.assertEqual(cached_cond[0][0].data[0], 4.0)
            self.assertEqual(cached_cond[0][0].device, "cpu")
            self.assertNotIn("mutated", cached_cond[0][1])

            # Changing ref_video_resolution misses cache and passes new max_area.
            engine.calls.clear()
            r3 = self._run_generate(
                engine, root, seed=20, ref_video_paths=[ref2], ref_video_resolution="384p"
            )
            self.assertNotIn("encoding_cached", r3)
            self.assertIn(("ref_video", "upload_b.mp4", 672 * 384), engine.calls)

            # Switching video_vae reloads VAE and misses cache.
            engine.calls.clear()
            r4 = self._run_generate(
                engine,
                root,
                seed=20,
                ref_video_paths=[ref2],
                ref_video_resolution="384p",
                video_vae="sol",
            )
            self.assertNotIn("encoding_cached", r4)
            self.assertIn(("load_components", SOL_VIDEO_VAE), engine.calls)
            self.assertEqual(r4["models"]["vae"], SOL_VIDEO_VAE)

    def test_dwd_uses_dwd_decode_and_skips_vae_decode(self):
        engine = FakeEngine()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            res = self._run_generate(
                engine,
                root,
                lora="pih3-1.5-2step-dwd-sparse",
                prompt="A futuristic city",
                seed=7,
            )
            self.assertIn(("dwd_decode",), engine.calls)
            self.assertFalse(any(c[0] == "vae_decode" for c in engine.calls))
            self.assertEqual(res["models"]["vae"], "DWD")
            self.assertTrue(res["models"]["dwd"])

    def test_cond_cache_lru_eviction(self):
        engine = FakeEngine()
        for i in range(video_pipeline.MAX_COND_CACHE + 3):
            video_pipeline._cache_put(engine, f"k{i}", [(FakeTensor([float(i)]), {})])
        self.assertEqual(len(engine._video_cond_cache), video_pipeline.MAX_COND_CACHE)
        self.assertNotIn("k0", engine._video_cond_cache)
        self.assertIn(f"k{video_pipeline.MAX_COND_CACHE + 2}", engine._video_cond_cache)
