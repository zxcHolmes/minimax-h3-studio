"""History regression tests."""

from api_support import APIAppTestCase
from server_settings import JOB_MODES


class HistoryTests(APIAppTestCase):
    async def test_history_kind_filters_count_and_pagination(self):
        for mode in (
            "t2v",
            "i2v",
            "fl2v",
            "r2v",
            "upscale",
            "t2i",
            "t2i",
            "t2m",
            "i23d",
        ):
            self.store.create(mode=mode, prompt="test", refs=[])
        for kind, modes, count in (
            ("video", {"t2v", "i2v", "fl2v", "r2v", "upscale"}, 5),
            ("image", {"t2i"}, 2),
            ("music", {"t2m"}, 1),
            ("3d", {"i23d"}, 1),
        ):
            response = await self.client.get("/api/jobs", params={"kind": kind})
            data = await self.ok_data(response)
            jobs = data["list"]
            self.assertEqual(data["total"], count)
            self.assertEqual(int(response.headers["X-Total-Count"]), count)
            self.assertEqual(len(jobs), count)
            self.assertTrue(all(j["mode"] in modes for j in jobs))
        first = await self.ok_data(await self.client.get("/api/jobs?kind=image&page=1&page_size=1"))
        second_resp = await self.client.get("/api/jobs?kind=image&page=2&page_size=1")
        second = await self.ok_data(second_resp)
        self.assertEqual(second_resp.headers["X-Total-Count"], "2")
        self.assertEqual((first["page"], first["page_size"], second["page"]), (1, 1, 2))
        self.assertNotEqual(first["list"][0]["id"], second["list"][0]["id"])
        all_resp = await self.client.get("/api/jobs")
        all_data = await self.ok_data(all_resp)
        self.assertEqual(all_resp.headers["X-Total-Count"], "9")
        self.assertEqual(len(all_data["list"]), 9)

    async def test_empty_and_invalid_history_filters(self):
        response = await self.client.get("/api/jobs?kind=3d")
        data = await self.ok_data(response)
        self.assertEqual(data["list"], [])
        self.assertEqual(data["total"], 0)
        self.assertEqual(response.headers["X-Total-Count"], "0")
        for query in ("kind=unknown", "limit=nan", "offset=bad"):
            response = await self.client.get("/api/jobs?" + query)
            await self.fail_body(response)

    async def test_music_history_filters_models_and_includes_legacy_minimax_jobs(self):
        legacy = self.store.create(mode="t2m", prompt="Legacy")
        minimax = self.store.create(mode="t2m", prompt="MiniMax", audio_model="minimax-music-3")
        ace = self.store.create(mode="t2m", prompt="ACE", audio_model="ace-music-v1-flash")
        for model, expected in (("minimax-music-3", [minimax, legacy]), ("ace-music-v1-flash", [ace])):
            response = await self.client.get("/api/jobs", params={"kind": "music", "audio_model": model})
            data = await self.ok_data(response)
            self.assertEqual(response.headers["X-Total-Count"], str(len(expected)))
            self.assertEqual([job["id"] for job in data["list"]], [job["id"] for job in expected])
        response = await self.client.get("/api/jobs?kind=speech&audio_model=ace-music-v1-flash")
        await self.fail_body(response)

    async def test_retired_text_batches_leave_the_queue_and_stay_off_the_api(self):
        pending = self.store.create(mode="llm", prompt="Pending text batch", refs=[])
        completed = self.store.create(mode="llm", prompt="Previous text batch", refs=[])
        self.store.update(completed["id"], status="done", result={"output": "old.jsonl"})
        media = self.store.create(mode="t2v", prompt="Video", refs=[])
        previous_outputs = self.settings.data / "llm"
        previous_outputs.mkdir()
        output = previous_outputs / "old.jsonl"
        output.write_text("{}\n")

        self.store.retire_unsupported(JOB_MODES)
        self.assertEqual(self.store.queued_ids(), [media["id"]])
        self.assertEqual(self.store.get(pending["id"])["status"], "failed")
        self.assertEqual(self.store.get(completed["id"])["status"], "done")
        self.assertTrue(output.is_file())

        response = await self.client.get("/api/jobs")
        data = await self.ok_data(response)
        self.assertEqual(response.headers["X-Total-Count"], "1")
        self.assertEqual(data["list"][0]["id"], media["id"])
        await self.fail_body(await self.client.get("/api/jobs?kind=llm"))
        await self.fail_body(await self.client.post("/api/jobs", data={"kind": "llm"}))
        await self.fail_body(await self.client.get(f"/api/jobs/{completed['id']}"))
        self.assertEqual((await self.client.get("/files/llm/old.jsonl")).status, 404)
