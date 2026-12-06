"""Full HD exports through the HTTP API, with a short synthetic video."""

import asyncio
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

from api_support import APIAppTestCase
from pipelines import media


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg tools required")
class VideoExportTests(APIAppTestCase):
    async def test_export_upscale_at_source_rate_and_30_fps(self):
        source = self.settings.videos / "upscaled.mp4"
        process = await asyncio.create_subprocess_exec(
            "ffmpeg", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=272x480:rate=24:duration=1",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
            "-c:v", "mpeg4", "-c:a", "aac", str(source),
        )
        self.assertEqual(await process.wait(), 0)
        original = source.read_bytes()
        job = self.store.create(
            mode="upscale", prompt="Source", width=272, height=480,
        )
        self.store.update(job["id"], status="done", video=source.name)
        route = f"/api/jobs/{job['id']}/export"

        response = await self.client.post(route, data={"fps": "random"})
        self.assertEqual(response.status, 400)
        for fields, target_rate in (({}, 30), ({"fps": "source"}, 24)):
            with self.subTest(fps=target_rate):
                response = await self.client.post(route, data=fields)
                self.assertEqual(response.status, 200)
                self.assertEqual(response.content_type, "video/mp4")
                self.assertIn("_1080p", response.headers["Content-Disposition"])
                result = self.settings.data / "exported.mp4"
                result.write_bytes(await response.read())
                probe = await asyncio.create_subprocess_exec(
                    "ffprobe", "-v", "error", "-show_entries",
                    "stream=codec_name,width,height,r_frame_rate,nb_frames,duration", "-of", "json", str(result),
                    stdout=asyncio.subprocess.PIPE,
                )
                stdout, _ = await probe.communicate()
                self.assertEqual(probe.returncode, 0)
                video, audio = json.loads(stdout)["streams"]
                self.assertEqual((video["width"], video["height"]), (1080, 1920))
                self.assertEqual(video["codec_name"], "h264")
                self.assertEqual(video["r_frame_rate"], f"{target_rate}/1")
                self.assertEqual(int(video["nb_frames"]), target_rate)
                self.assertEqual(float(video["duration"]), 1.0)
                self.assertEqual(audio["codec_name"], "aac")
                self.assertAlmostEqual(float(audio["duration"]), 1.0, delta=0.03)
        self.assertEqual(source.read_bytes(), original)
        self.assertTrue(self.worker.queue.empty())
        self.assertEqual(list(self.settings.data.glob("video-export-*")), [])

    async def test_export_requires_an_existing_finished_video(self):
        job = self.store.create(mode="t2v", width=960, height=544, prompt="Queued")
        route = f"/api/jobs/{job['id']}/export"
        response = await self.client.post(route)
        self.assertEqual(response.status, 400)
        self.store.update(job["id"], status="done", video="missing.mp4")
        response = await self.client.post(route)
        self.assertEqual(response.status, 404)


class SaveVideoFallbackTests(unittest.TestCase):
    def test_save_video_prefers_nvenc_and_falls_back_to_libx264_veryfast(self):
        calls = []

        def fake_encode(images, fps, audio, path, *, codec, options):
            calls.append((codec, dict(options)))
            if codec == "h264_nvenc":
                Path(path).write_bytes(b"partial")
                raise RuntimeError("nvenc unavailable")
            self.assertFalse(Path(path).exists())
            Path(path).write_bytes(b"ok")

        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "clip.mp4"
            with mock.patch.object(media, "_encode_mp4", side_effect=fake_encode):
                media._save_video("imgs", 24.0, None, out)
            self.assertEqual(out.read_bytes(), b"ok")
        self.assertEqual(
            calls,
            [
                ("h264_nvenc", {"preset": "p4", "cq": "19", "rc": "vbr"}),
                ("libx264", {"preset": "veryfast", "crf": "18"}),
            ],
        )
