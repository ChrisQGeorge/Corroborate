"""Shared fixtures for the edge-config tests (Caddy adapted JSON, oauth2-proxy cfg).

Inputs are produced by tests/scripts/static/caddy.sh (writes $CADDY_ADAPTED_DIR/caddy-<env>.json) and read from the repo.
A missing input is a FAILURE, never a skip: a skipped guard looks like a green guard.

Known gaps: `gap(reason, expires)` marks a known limitation (planned hardening) as xfail(strict). It is visible in the report,
flips to a hard failure the day the gap is closed (strict) and flips to a hard failure when `expires` passes. It is the only
sanctioned way to keep a known-failing guard out of the way, and it needs a written reason and an expiry (same rule as check-ignores.sh).
"""
import datetime
import json
import os
import re
from pathlib import Path

import pytest

ROOT = Path(os.environ.get("REPO_ROOT", Path(__file__).resolve().parents[2]))
ADAPTED = Path(os.environ.get("CADDY_ADAPTED_DIR", "/tmp/corroborate-static"))
ENVS = ["dev", "staging", "prod"]
DEPLOYED = ["staging", "prod"]  # real domain + ACME; dev is the local-CA stack


def _expired(expires: str) -> bool:
    return datetime.date.fromisoformat(expires) < datetime.date.today()


def gap(reason: str, expires: str):
    """Decorator: strict xfail until `expires`, then a plain failing test (the gap must be fixed or re-justified)."""
    if _expired(expires):
        return lambda fn: fn
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", expires) or not reason.strip():
        raise ValueError("gap() needs a reason and expires=YYYY-MM-DD")
    return pytest.mark.xfail(strict=True, reason=f"{reason} (known gap, expires {expires})")


@pytest.fixture(params=ENVS)
def env(request):
    return request.param


@pytest.fixture
def caddy(env):
    p = ADAPTED / f"caddy-{env}.json"
    assert p.is_file(), f"{p} missing: run tests/scripts/static/caddy.sh first (it adapts the Caddyfile per environment)"
    return json.loads(p.read_text())


@pytest.fixture
def server(caddy):
    servers = caddy["apps"]["http"]["servers"]
    assert len(servers) == 1, f"expected exactly one HTTP server, got {list(servers)}"
    return next(iter(servers.values()))


# ---- walking the adapted route tree -------------------------------------------------------------------------------
def uncond(handler):
    """handler plus every handler that runs unconditionally inside it (route without a matcher)."""
    yield handler
    if handler.get("handler") == "subroute":
        for r in handler.get("routes", []):
            if not r.get("match"):
                for h in r.get("handle", []):
                    yield from uncond(h)


def walk(routes, before=(), matchers=()):
    """Yield (handler, handlers_that_ran_before_unconditionally, matcher_chain) for every handler under `routes`."""
    prior = []
    for r in routes:
        m = matchers + tuple(r.get("match", []))
        seen = []
        for h in r.get("handle", []):
            ctx = tuple(before) + tuple(prior) + tuple(seen)
            yield h, ctx, m
            if h.get("handler") == "subroute":
                yield from walk(h.get("routes", []), ctx, m)
            seen.extend(uncond(h))
        if not r.get("match"):
            prior.extend(seen)


@pytest.fixture
def handlers(server):
    return list(walk(server["routes"]))


def dials(h):
    return [u.get("dial", "") for u in h.get("upstreams", [])]


def request_deletes(handler_list):
    out = set()
    for h in handler_list:
        if h.get("handler") == "headers":
            out |= {x.lower() for x in h.get("request", {}).get("delete", [])}
    return out
