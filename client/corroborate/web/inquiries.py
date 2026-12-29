"""Inquiry pages. For now only an empty home page, so the server has something to show."""

from fastapi import APIRouter, Request

from corroborate.web.common import render

router = APIRouter()


@router.get("/")
def home(request: Request):
    return render(request, "base.html")
