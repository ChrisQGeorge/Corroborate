"""Helpers for PLANNED tests.

Every planned test imports the not-yet-written module INSIDE the test body (never at collection time), so the file
always collects, the test fails today with ModuleNotFoundError, and strict xfail flips to a red XPASS the day the
module lands with the specified behaviour. The module/attribute names below are PROPOSED seams: when the real design
differs, change the test to the real name (keep the behaviour). Each test cites its doc section in the xfail reason.
"""
import importlib

import pytest


def need(module: str, *attrs: str):
    """Import `app.<module>` and return the named attributes (a single one unwrapped)."""
    m = importlib.import_module(f"app.{module}")
    got = [getattr(m, a) for a in attrs]
    return got[0] if len(got) == 1 else got


def module(name: str):
    """Import `app.<name>` (ModuleNotFoundError today)."""
    return importlib.import_module(f"app.{name}")


def planned(doc: str):
    """`@planned("docs/design/03-contribution-and-review.md §3 CR state machine")`"""
    return [pytest.mark.planned, pytest.mark.xfail(strict=True, reason=f"PLANNED: {doc}")]


def mark(doc: str):
    def deco(fn):
        for m in planned(doc):
            fn = m(fn)
        return fn
    return deco


ID = {"X-Auth-Request-User": "11111111-1111-4111-8111-111111111111", "X-Auth-Request-Preferred-Username": "alice", "X-Auth-Request-Email": "alice@example.com"}
