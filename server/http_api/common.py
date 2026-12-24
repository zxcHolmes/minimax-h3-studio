"""Shared HTTP response helpers aligned with the standard {success, data/message} envelope."""

from aiohttp import web
from model_provision import job_bundle


class APIError(Exception):
    """Domain/validation error converted into a standard HTTP 200 error envelope."""

    def __init__(self, message: str, *, data=None):
        super().__init__(message)
        self.message = message
        self.data = data


@web.middleware
async def api_error_middleware(request: web.Request, handler):
    try:
        return await handler(request)
    except APIError as exc:
        return respond_error(exc.message, data=exc.data)


def respond_json(data, *, headers=None):
    return web.json_response({"success": True, "data": data}, status=200, headers=headers)


def respond_message(message: str, *, headers=None):
    return web.json_response({"success": True, "message": message}, status=200, headers=headers)


def respond_error(message: str, *, data=None, headers=None, status: int = 200):
    payload = {"success": False, "message": message}
    if data is not None:
        payload["data"] = data
    return web.json_response(payload, status=status, headers=headers)


def bad_request(message: str):
    return respond_error(message)


def check_models(request, **job):
    manager = request.app["models"]
    if manager is None:
        return
    if key := job_bundle(job):
        manager.require(key)
    if job.get("video_vae") == "sol":
        manager.require("video-sol-vae")


def model_required(exc):
    return respond_error(
        str(exc),
        data={"model_id": exc.key, "models_url": f"/models#{exc.key}"},
    )
