"""Tests for optional self-signed Root CA / server TLS certificates and /ca.crt."""

import shutil
import ssl
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from aiohttp.test_utils import TestClient, TestServer

from api_support import server
from server_settings import ServerSettings
from tls_certs import build_ssl_context, ensure_tls_files


@unittest.skipUnless(shutil.which("openssl"), "openssl CLI required")
class TLSCertsTests(unittest.IsolatedAsyncioTestCase):
    def test_generates_reuses_ca_and_reissues_leaf_on_san_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            tls_dir = Path(tmp) / "tls"
            ca1, cert1, key1 = ensure_tls_files(tls_dir, extra_hosts=("studio.local",))
            ca_bytes = ca1.read_bytes()
            cert_bytes = cert1.read_bytes()
            self.assertIn(b"BEGIN CERTIFICATE", ca_bytes)
            self.assertIn(b"BEGIN CERTIFICATE", cert_bytes)

            # Second call with identical SAN reuses both CA and server cert.
            ca2, cert2, _ = ensure_tls_files(tls_dir, extra_hosts=("studio.local",))
            self.assertEqual(ca2.read_bytes(), ca_bytes)
            self.assertEqual(cert2.read_bytes(), cert_bytes)

            # Changing SAN re-signs the server cert while preserving the 100-year Root CA.
            ca3, cert3, _ = ensure_tls_files(tls_dir, extra_hosts=("studio.local", "10.0.0.42"))
            self.assertEqual(ca3.read_bytes(), ca_bytes)
            self.assertNotEqual(cert3.read_bytes(), cert_bytes)

            ctx = build_ssl_context(tls_dir, extra_hosts=("studio.local", "10.0.0.42"))
            self.assertIsInstance(ctx, ssl.SSLContext)

    async def test_health_transport_and_ca_endpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Disabled by default.
            off_settings = ServerSettings(comfyui=None, data=root / "off", web_dist=root / "web")
            off_app = server.make_app(off_settings, engine=SimpleNamespace(family=None, unet=None), start_worker=False)
            off_client = TestClient(TestServer(off_app))
            await off_client.start_server()
            try:
                health = (await (await off_client.get("/api/health")).json())["data"]
                self.assertEqual(
                    health["transport"],
                    {"http_port": 8190, "https_port": None, "ca_url": None},
                )
                self.assertEqual((await off_client.get("/ca.crt")).status, 404)
            finally:
                await off_client.close()
                off_app["store"]._db.close()

            # Enabled with generated CA.
            on_settings = ServerSettings(
                comfyui=None,
                data=root / "on",
                web_dist=root / "web",
                port=8190,
                https_enabled=True,
                https_port=8443,
            )
            ca_crt, _, _ = ensure_tls_files(on_settings.tls_dir)
            on_app = server.make_app(on_settings, engine=SimpleNamespace(family=None, unet=None), start_worker=False)
            on_client = TestClient(TestServer(on_app))
            await on_client.start_server()
            try:
                health = (await (await on_client.get("/api/health")).json())["data"]
                self.assertEqual(
                    health["transport"],
                    {"http_port": 8190, "https_port": 8443, "ca_url": "/ca.crt"},
                )
                resp = await on_client.get("/ca.crt")
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.content_type, "application/x-x509-ca-cert")
                self.assertEqual(await resp.read(), ca_crt.read_bytes())
            finally:
                await on_client.close()
                on_app["store"]._db.close()
