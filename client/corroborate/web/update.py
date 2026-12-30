"""The Update page. Opening it contacts nobody; only its two buttons do."""

import sys
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from corroborate import installer, launch, update
from corroborate.web.common import render

router = APIRouter()


def _page(request: Request, **context):
    updater = launch.updater()
    app = updater[0] if updater else None
    state = update.read_current(app) if app else {}
    current = state.get("current")
    running_it = current and current["folder"] == Path(sys.prefix).name
    backup = current.get("backup") if running_it else None
    context.setdefault("backup", backup or state.get("failed_backup"))
    context.setdefault("offer", request.app.state.offer)
    return render(
        request,
        "update.html",
        running=update.running(app),
        can_update=updater is not None,
        alpha=bool(app and update.alpha_wanted(app)),
        failed=state.get("failed"),
        **context,
    )


def _updater():
    updater = launch.updater()
    if updater is None:
        raise HTTPException(400, "This copy cannot update itself.")
    return updater


@router.get("/update")
def page(request: Request):
    return _page(request)


@router.post("/update/check")
async def check(request: Request):
    app, _, _ = _updater()
    alpha = (await request.form()).get("alpha") == "yes"
    message, request.app.state.offer = "", None
    try:
        update.set_alpha_wanted(app, alpha)
        running = update.running(app)
        request.app.state.offer = await run_in_threadpool(update.check, running, alpha)
    except update.Failed as error:
        message = str(error)
    except OSError as error:
        message = f"Could not save the setting: {error.strerror}"
    return _page(request, message=message)


@router.post("/update/install")
async def install(request: Request):
    app, uv, launcher = _updater()
    state = request.app.state
    # What the last check showed. The form itself says nothing about what to install.
    offer = state.offer
    if offer is None:
        return _page(request, message="Check for updates first.")
    collection = state.root if state.back_up else None
    try:
        copy = await run_in_threadpool(installer.install, app, uv, offer, launcher, collection)
    except update.Failed as error:
        return _page(request, message=f"The update failed. {error}")
    state.restart = True
    response = _page(request, restarting=True, offer=offer, backup=copy)
    response.background = BackgroundTask(state.stop)  # after the page is sent
    return response
