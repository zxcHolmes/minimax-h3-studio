"""Audio tool jobs through multipart submission, the worker and result URLs."""

import asyncio
import io
import sys
import threading
import wave
from pathlib import Path
from unittest.mock import patch

from aiohttp import FormData
from api_support import APIAppTestCase
from audio_tools_catalog import AUK, FILES, SOULX
from audio_tools_inference import mix_cover
from pipelines import audio_tools


def wav(seconds=3):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        audio.writeframes(b"\x00\x01" * (8000 * seconds))
    return buffer.getvalue()


def test_stereo_cover_preserves_backing_tail_and_sample_count():
    import numpy as np

    voice = np.array([0.1, 0.2])
    backing = np.array([[0, 0.1], [0, 0.2], [0.25, -0.25]])
    mixed = mix_cover(voice, backing, 4)
    np.testing.assert_allclose(mixed, [[0.1, 0.2], [0.2, 0.4], [0.25, -0.25], [0, 0]])


def test_cover_gain_is_applied_to_the_vocal_only():
    import numpy as np

    voice = np.array([0.1, 0.2])
    backing = np.array([[0, 0.1], [0.05, 0.2], [0.25, -0.25]])
    mixed = mix_cover(voice, backing, 3, vocal_gain_db=20 * np.log10(2))
    np.testing.assert_allclose(mixed, [[0.2, 0.3], [0.45, 0.6], [0.25, -0.25]])


class AudioToolsTest(APIAppTestCase):
    def install_fixture(self, model):
        root = self.settings.audio_tools / model
        module = "soulxsinger" if model == SOULX else "src/auk"
        (root / "source" / module).mkdir(parents=True)
        interpreter = root / ".venv/bin/python"
        interpreter.parent.mkdir(parents=True)
        interpreter.symlink_to(sys.executable)
        for package in ("torch", "torchaudio", "transformers", "auk"):
            (root / ".venv/lib/python3.12/site-packages" / package).mkdir(parents=True)
        for _, _, folder, names in FILES[model]:
            for name in names:
                asset = root / folder / name
                asset.parent.mkdir(parents=True, exist_ok=True)
                asset.touch()

    async def post(self, kind, *, seconds=3, reference=False, **fields):
        form = FormData()
        form.add_field("kind", kind)
        form.add_field("media", wav(seconds), filename="song.wav")
        if reference:
            form.add_field("voice_audio", wav(), filename="voice.wav")
        for key, value in fields.items():
            form.add_field(key, value)
        return await self.client.post("/api/jobs", data=form)

    async def test_cover_submission_worker_and_cleanup(self):
        await self.fail_body(await self.post("cover", reference=True))
        self.install_fixture(SOULX)
        with patch("audio_tools_catalog.ffmpeg_path", return_value="ffmpeg"):
            presets = await self.ok_data(await self.client.get("/api/presets"))
            self.assertTrue(presets["audio_tools"]["cover"]["available"])
            self.assertEqual(
                presets["audio_tools"]["cover"]["vocal_gain_db"]["default"], 3
            )
            self.assertFalse(presets["audio_tools"]["audio_edit"]["available"])
            await self.fail_body(await self.post("cover"))
            for invalid in ("nan", "13", "loud"):
                rejected = await self.post(
                    "cover", reference=True, vocal_gain_db=invalid
                )
                await self.fail_body(rejected)
            response = await self.post("cover", reference=True, source_type="mix")
            job = await self.ok_data(response)
            self.assertEqual(job["prompt"], "song.wav")
            self.assertEqual(job["audio_options"]["vocal_gain_db"], 3)
            runner = Path(self.temp.name) / "cover.py"
            runner.write_text(
                "import json, shutil, sys\nfrom pathlib import Path\n"
                "work = Path(sys.argv[2])\nrequest = json.loads((work / 'request.json').read_text())\n"
                "assert Path(request['reference']).is_file()\n"
                "assert request['vocal_gain_db'] == 3\n"
                "shutil.copyfile(request['media'], work / 'output.wav')\n"
            )
            self.worker.engine.process_audio = audio_tools.run
            with patch.object(audio_tools, "RUNNER", runner):
                await asyncio.to_thread(self.worker._run_one, job["id"])
        history = (await self.ok_data(await self.client.get("/api/jobs?kind=cover")))["list"]
        job = history[0]
        self.assertEqual(job["status"], "done")
        self.assertEqual(job["result"]["seconds"], 3)
        paths = [job["audio_url"], job["reference_audio_url"], job["input_media_url"]]
        for url in paths:
            self.assertEqual((await self.client.get(url)).status, 200)
        await self.ok_msg(await self.client.delete(f"/api/jobs/{job['id']}"))
        for url in paths:
            self.assertEqual((await self.client.get(url)).status, 404)

    async def test_auk_form_and_running_cancel(self):
        self.install_fixture(AUK)
        with patch("audio_tools_catalog.ffmpeg_path", return_value="ffmpeg"):
            await self.fail_body(
                await self.post("audio_edit", seconds=16, edit_task="extract")
            )
            await self.fail_body(
                await self.post("audio_edit", edit_task="lyrics", original="old")
            )
            response = await self.post(
                "audio_edit", edit_task="lyrics", original="春天", replacement="夏天"
            )
        job = await self.ok_data(response)
        self.assertIn('Change "春天" to "夏天"', job["prompt"])
        self.assertEqual(
            (await self.ok_data(await self.client.get("/api/jobs?kind=cover")))["list"], []
        )
        runner = Path(self.temp.name) / "edit.py"
        marker = Path(self.temp.name) / "editing"
        runner.write_text(
            f"from pathlib import Path\nimport time\nPath({str(marker)!r}).touch()\ntime.sleep(60)\n"
        )
        self.worker.engine.process_audio = audio_tools.run
        # The worker should cancel an actual subprocess while it owns the job.
        with (
            patch("audio_tools_catalog.ffmpeg_path", return_value="ffmpeg"),
            patch.object(audio_tools, "RUNNER", runner),
        ):
            thread = threading.Thread(target=self.worker._run_one, args=(job["id"],))
            thread.start()
            try:
                for _ in range(100):
                    if marker.exists():
                        break
                    await asyncio.sleep(0.02)
                self.assertTrue(marker.exists())
                self.assertEqual(
                    (await self.client.post(f"/api/jobs/{job['id']}/cancel")).status,
                    200,
                )
            finally:
                self.worker.cancel(job["id"])
                await asyncio.to_thread(thread.join, 3)
        self.assertFalse(thread.is_alive())
        self.assertEqual(self.store.get(job["id"])["status"], "canceled")
        self.assertEqual(list(self.settings.data.glob(".audio-*")), [])
