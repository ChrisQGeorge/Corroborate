"""Inquiry pages."""

from fastapi import APIRouter, Request

from corroborate.web.common import render

router = APIRouter()


@router.get("/")
def home(request: Request):
    return render(request, "base.html")
