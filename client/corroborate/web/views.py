"""Timeline."""


from fastapi import APIRouter, Request

from corroborate import timeline
from corroborate.web.common import load, render

router = APIRouter()


@router.get("/timeline")
def show_timeline(request: Request):
    return render(request, "timeline.html", entries=timeline.entries(load(request)))
