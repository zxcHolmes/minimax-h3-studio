"""Tests for optional password authentication, HF source defaults, and Colab assets."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from aiohttp.test_utils import TestClient, TestServer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))
import app as server
from http_api.auth import COOKIE_NAME, issue_token, verify_token
from server_settings import ServerSettings


class AuthAndHfSourceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.web_dist = Path(self.temp.name) / "web"
        self.web_dist.mkdir()
        (self.web_dist / "index.html").write_text("<html><body>studio</body></html>")
        self.settings = ServerSettings(
            comfyui=None,
            data=Path(self.temp.name) / "data",
            web_dist=self.web_dist,
            auth_password="super-secret-password",
            hf_source="huggingface",
        )
        self.settings.prepare_directories()
        (self.settings.pictures / "sample.png").write_bytes(b"png-bytes")
        app = server.make_app(
            self.settings, engine=SimpleNamespace(family=None, unet=None), start_worker=False
        )
        self.store, self.worker = app["store"], app["worker"]
        self.worker.state = "ready"
        self.client = TestClient(TestServer(app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        self.store._db.close()
        self.temp.cleanup()

    async def test_unauthenticated_access_is_blocked_on_api_and_files_only(self):
        # Frontend shell stays accessible so the login UI can render.
        res = await self.client.get("/")
        self.assertEqual(res.status, 200)
        self.assertIn("studio", await res.text())

        # Liveness probe returns 200 OK without auth.
        res = await self.client.get("/health")
        self.assertEqual(res.status, 200)
        self.assertEqual(await res.text(), "OK")

        # Auth status reports enabled + unauthenticated.
        res = await self.client.get("/api/auth/status")
        self.assertEqual(res.status, 200)
        self.assertEqual(await res.json(), {"success": True, "data": {"enabled": True, "authenticated": False}})

        # Health returns minimal state without leaking details (keeps healthchecks working).
        res = await self.client.get("/api/health")
        self.assertEqual(res.status, 200)
        self.assertEqual(await res.json(), {"success": True, "data": {"state": "ready", "auth_required": True}})

        # Protected API & static file endpoints reject unauthenticated requests.
        for path in ("/api/presets", "/api/jobs", "/api/models", "/files/pictures/sample.png"):
            res = await self.client.get(path)
            self.assertEqual(res.status, 401, path)
            data = await res.json()
            self.assertIs(data["success"], False)
            self.assertTrue(data["auth_required"])

    async def test_login_cookie_and_logout_lifecycle(self):
        bad = await self.client.post("/api/auth/login", json={"password": "wrong"})
        self.assertEqual(bad.status, 401)

        # Behind HTTPS reverse proxy (e.g. Cloudflare Tunnel), cookie must be Secure + HttpOnly.
        proxied = await self.client.post(
            "/api/auth/login",
            json={"password": "super-secret-password"},
            headers={"X-Forwarded-Proto": "https"},
        )
        self.assertEqual(proxied.status, 200)
        proxied_cookie = proxied.cookies.get(COOKIE_NAME)
        self.assertIsNotNone(proxied_cookie)
        self.assertTrue(proxied_cookie["httponly"])
        self.assertTrue(proxied_cookie["secure"])

        # Direct HTTP session (local dev / TestClient) gets non-Secure HttpOnly cookie and works end-to-end.
        ok = await self.client.post(
            "/api/auth/login",
            json={"password": "super-secret-password"},
        )
        self.assertEqual(ok.status, 200)
        self.assertEqual((await ok.json())["data"]["authenticated"], True)
        cookie = ok.cookies.get(COOKIE_NAME)
        self.assertIsNotNone(cookie)
        self.assertTrue(cookie["httponly"])
        self.assertFalse(cookie["secure"])

        # Authenticated session can fetch presets, full health, and media files.
        presets = await self.client.get("/api/presets")
        self.assertEqual(presets.status, 200)
        presets_data = (await presets.json())["data"]
        self.assertEqual(presets_data["default_hf_source"], "huggingface")

        health = await self.client.get("/api/health")
        self.assertEqual(health.status, 200)
        health_data = (await health.json())["data"]
        self.assertEqual(health_data["state"], "ready")
        self.assertNotIn("auth_required", health_data)
        self.assertIn("transport", health_data)

        media = await self.client.get("/files/pictures/sample.png")
        self.assertEqual(media.status, 200)
        self.assertEqual(await media.read(), b"png-bytes")

        # Logout clears access.
        out = await self.client.post("/api/auth/logout")
        self.assertEqual(out.status, 200)
        after = await self.client.get("/api/presets")
        self.assertEqual(after.status, 401)

    async def test_bearer_token_supports_raw_password_and_signed_token(self):
        res = await self.client.get(
            "/api/presets",
            headers={"Authorization": "Bearer super-secret-password"},
        )
        self.assertEqual(res.status, 200)

        token = issue_token("super-secret-password")
        res = await self.client.get(
            "/api/jobs",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(res.status, 200)

        res = await self.client.get(
            "/api/jobs",
            headers={"Authorization": "Bearer wrong-token"},
        )
        self.assertEqual(res.status, 401)

    def test_token_expiration_and_password_rotation(self):
        token = issue_token("pw-a", ttl=60, now=1000)
        self.assertTrue(verify_token(token, "pw-a", now=1030))
        self.assertFalse(verify_token(token, "pw-a", now=1061))
        self.assertFalse(verify_token(token, "pw-b", now=1030))


class AuthDisabledDefaultTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(
            comfyui=None,
            data=Path(self.temp.name),
            web_dist=Path(self.temp.name) / "web",
        )
        app = server.make_app(
            self.settings, engine=SimpleNamespace(family=None, unet=None), start_worker=False
        )
        self.store, self.worker = app["store"], app["worker"]
        self.worker.state = "ready"
        self.client = TestClient(TestServer(app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        self.store._db.close()
        self.temp.cleanup()

    async def test_auth_disabled_preserves_open_access(self):
        status = await self.client.get("/api/auth/status")
        self.assertEqual(status.status, 200)
        self.assertEqual(await status.json(), {"success": True, "data": {"enabled": False, "authenticated": True}})

        presets = await self.client.get("/api/presets")
        self.assertEqual(presets.status, 200)
        self.assertEqual((await presets.json())["data"]["default_hf_source"], "hf-mirror")


class ColabAssetsTests(unittest.TestCase):
    def test_colab_setup_script_bash_syntax(self):
        result = subprocess.run(
            ["bash", "-n", str(ROOT / "scripts/colab_setup.sh")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_colab_launch_script_python_syntax(self):
        result = subprocess.run(
            [sys.executable, "-m", "py_compile", str(ROOT / "scripts/colab_launch.py")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_colab_notebook_is_valid_nbformat_json(self):
        nb_path = ROOT / "colab/minimax_h3_studio.ipynb"
        nb = json.loads(nb_path.read_text(encoding="utf-8"))
        self.assertEqual(nb["nbformat"], 4)
        self.assertGreaterEqual(len(nb["cells"]), 5)
        for cell in nb["cells"]:
            if cell["cell_type"] == "code":
                compile("".join(cell["source"]), "<colab-cell>", "exec")
