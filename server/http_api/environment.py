"""Storage diagnostics and admission while the runtime is unavailable."""

import asyncio
from .common import APIError, respond_json


async def status(request):
    controller = request.app["environment"]
    return respond_json(
        await asyncio.to_thread(controller.view),
        headers={"Cache-Control": "no-store"},
    )


def require_inference_environment(request):
    controller = request.app.get("environment")
    if controller and controller.setup_required:
        raise APIError(
            "Check the Studio mounts and GPU connection on the Environment page.",
            data={"environment_url": "/environment"},
        )
