"""MiniMax-H3 Studio HTTP entry point and application wiring."""

import asyncio
from dataclasses import replace
import logging
from pathlib import Path
import signal
import sqlite3
from tempfile import TemporaryDirectory
from aiohttp import web
from h3_engine import H3Engine
from h3_jobs import JobStore
from model_catalog import LEGACY_PRESETS
from server_settings import JOB_MODES, ServerSettings
from job_worker import Worker
from model_provision import ModelManager
from http_api import auth, common, system, jobs, submissions, frontend, video_exports, environment as environment_api
from studio_environment import StudioEnvironment
from tls_certs import build_ssl_context


def open_store(settings):
    settings.prepare_directories()
    store = JobStore(settings.database)
    try:
        store.backfill_lora(LEGACY_PRESETS)
        store.retire_unsupported(JOB_MODES)
        store.fail_running("server restarted while the job was running")
    except sqlite3.Error:
        store.close()
        raise
    return store


def make_app(settings=None, engine=None, *, start_worker=True, model_manager=None, manage_environment=False):
    settings = settings or ServerSettings.from_env()
    desired_settings = settings
    data_issue = None
    recovery = None
    try:
        store = open_store(settings)
    except (OSError, sqlite3.Error) as exc:
        if not manage_environment:
            raise
        logging.getLogger("h3").error("Unable to open Studio storage: %s", exc)
        data_issue = "Studio cannot write its data or SQLite directory. Check the mounts and permissions."
        recovery = TemporaryDirectory(prefix="studio-recovery-")
        settings = replace(settings, data=Path(recovery.name), sqlite_dir=None)
        store = open_store(settings)
    engine = (
        engine
        if engine is not None
        else H3Engine(settings.comfyui, settings.comfy_args, audio_settings=settings)
    )
    if model_manager is None and (start_worker or manage_environment):
        model_manager = ModelManager(desired_settings)
    worker = Worker(store, engine, settings)
    app = web.Application(client_max_size=256 * 1024**2, middlewares=[auth.auth_middleware, common.api_error_middleware])
    if manage_environment:
        controller = StudioEnvironment(desired_settings, worker, data_issue)
        app["environment"] = controller
        app.router.add_get("/api/environment", environment_api.status)

        async def close_environment(_app):
            if getattr(engine, "audio_cpp", None):
                engine.audio_cpp.stop()
            if recovery is not None:
                store.close()
                recovery.cleanup()

        app.on_cleanup.append(close_environment)
    app["settings"], app["store"], app["worker"] = settings, store, worker
    app["models"] = model_manager
    video_exports.setup(app)
    app.router.add_get("/health", system.liveness)
    app.router.add_get("/api/auth/status", auth.status)
    app.router.add_post("/api/auth/login", auth.login)
    app.router.add_post("/api/auth/logout", auth.logout)
    app.router.add_get("/api/health", system.health)
    app.router.add_get("/ca.crt", system.ca_cert)
    app.router.add_get("/api/presets", system.presets)
    app.router.add_get("/api/models", system.models)
    app.router.add_get("/api/models/{id}", system.model)
    app.router.add_post("/api/models/{id}/prepare", system.prepare_model)
    app.router.add_post("/api/models/{id}/pause", system.pause_model)
    app.router.add_get("/api/jobs", jobs.list_jobs)
    app.router.add_post("/api/jobs", submissions.create_job)
    app.router.add_get("/api/jobs/{id}", jobs.get_job)
    app.router.add_post("/api/jobs/{id}/cancel", jobs.cancel_job)
    app.router.add_post("/api/jobs/{id}/upscale", jobs.upscale_job)
    app.router.add_post("/api/upscale", jobs.upscale_upload)
    app.router.add_post("/api/unload", system.unload)
    app.router.add_post("/api/dictate", system.dictate)
    app.router.add_delete("/api/jobs/{id}", jobs.delete_job)
    for name, folder in (
        ("models3d", settings.models3d),
        ("videos", settings.videos),
        ("pictures", settings.pictures),
        ("music", settings.music),
        ("thumbs", settings.thumbs),
        ("uploads", settings.uploads),
        ("speech", settings.speech),
        ("transcripts", settings.transcripts),
    ):
        app.router.add_static(f"/files/{name}", folder)
    app.router.add_get("/{path:.*}", frontend.frontend)

    if start_worker and not manage_environment:

        async def start(_app):
            worker.start()

        app.on_startup.append(start)
    if model_manager is not None:
        async def close_models(_app):
            await asyncio.to_thread(model_manager.close)

        app.on_cleanup.append(close_models)
    return app


async def run_server(app, settings):
    log = logging.getLogger("h3")
    controller = app.get("environment")
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    try:
        http_site = web.TCPSite(runner, settings.host, settings.port)
        await http_site.start()
        log.info(
            "listening on http://%s:%d (auth=%s, hf_source=%s)",
            settings.host,
            settings.port,
            "enabled" if settings.auth_password else "disabled",
            settings.hf_source,
        )

        if settings.https_enabled:
            try:
                if settings.https_port == settings.port:
                    raise ValueError("HTTPS must use a different port from HTTP")
                ssl_context = build_ssl_context(settings.tls_dir, extra_hosts=settings.tls_hosts)
                https_site = web.TCPSite(runner, settings.host, settings.https_port, ssl_context=ssl_context)
                await https_site.start()
                log.info("listening on https://%s:%d (CA cert at /ca.crt)", settings.host, settings.https_port)
            except (OSError, RuntimeError, ValueError) as exc:
                if controller is None:
                    raise
                controller.tls_error = str(exc)
                log.exception("HTTPS setup failed; serving HTTP")
        if controller is not None:
            controller.start_worker()

        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop.set)
            except NotImplementedError:
                pass
        await stop.wait()
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    settings = ServerSettings.from_env()
    app = make_app(settings, manage_environment=True)
    try:
        asyncio.run(run_server(app, app["settings"]))
    except KeyboardInterrupt:
        pass
