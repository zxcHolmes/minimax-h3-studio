"""Docker mount reporting and admission when required storage is unavailable."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from aiohttp.test_utils import TestClient, TestServer

from api_support import APIAppTestCase, server
from server_settings import ServerSettings


class EnvironmentSetupTest(APIAppTestCase):
    async def asyncSetUp(self):
        self.temp = TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.settings = ServerSettings(
            None, self.root / "data", self.root / "web", sqlite_dir=self.root / "sqlite",
        )
        self.settings.web_dist.mkdir()
        (self.settings.web_dist / "index.html").write_text("Studio")
        app = self.app(self.settings)
        self.store, self.worker = app["store"], app["worker"]
        self.client = TestClient(TestServer(app))
        await self.client.start_server()

    @staticmethod
    def app(settings):
        engine = SimpleNamespace(family=None, unet=None)
        return server.make_app(settings, engine=engine, start_worker=False, manage_environment=True)

    async def test_storage_shows_the_database_directory_and_blocks_inference_without_comfyui(self):
        self.assertEqual((await self.client.get("/environment")).status, 200)
        health = await self.ok_data(await self.client.get("/api/health"))
        self.assertTrue(health["setup_required"])
        status = await self.ok_data(await self.client.get("/api/environment"))
        storage = {row["id"]: row for row in status["storage"]}
        self.assertIn("ComfyUI", status["issue"])
        self.assertEqual(storage["data"]["path"], str(self.root / "data"))
        self.assertEqual(storage["sqlite"]["path"], str(self.root / "sqlite/jobs.db"))
        self.assertTrue(storage["sqlite"]["writable"])
        self.assertGreater(storage["sqlite"]["size"], 0)
        self.assertFalse((self.root / "data/jobs.db").exists())
        self.assertNotIn("checks", status)
        response = await self.client.post("/api/jobs", data={"prompt": "Moon over water"})
        body = await self.fail_body(response)
        self.assertEqual(body["data"]["environment_url"], "/environment")
        self.assertEqual(self.store.queued_ids(), [])

    async def test_invalid_data_mount_still_reports_its_configured_path(self):
        mount = self.root / "invalid-data"
        mount.write_text("This mount is a file.")
        settings = replace(self.settings, data=mount, sqlite_dir=None)
        async with TestClient(TestServer(self.app(settings))) as client:
            status = await self.ok_data(await client.get("/api/environment"))
            self.assertTrue(status["setup_required"])
            self.assertIn("SQLite directory", status["issue"])
            storage = {row["id"]: row for row in status["storage"]}
            self.assertEqual(storage["data"]["path"], str(mount))
            self.assertFalse(storage["data"]["writable"])
            self.assertEqual(storage["sqlite"]["path"], str(mount / "jobs.db"))
            self.assertFalse(storage["sqlite"]["exists"])
        self.assertEqual(mount.read_text(), "This mount is a file.")
