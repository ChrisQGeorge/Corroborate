"""Static guards on the rate-limit service (ratelimit/nginx.conf and its compose definition). Stdlib and pytest only."""
import os
import re
from pathlib import Path

import pytest

ROOT = Path(os.environ.get("REPO_ROOT", Path(__file__).resolve().parents[2]))
CONF = (ROOT / "ratelimit/nginx.conf").read_text()
COMPOSE = (ROOT / "docker-compose.yml").read_text()
SERVICE = re.search(r"^  ratelimit:\n(.*?)(?=^\S|^  \S|\Z)", COMPOSE, re.M | re.S).group(1)
LIMITS = {"login": ("20r/m", "10"), "register": ("5r/m", "5"), "reset": ("10r/m", "5"), "oauth2": ("60r/m", "20"),
          "api": ("10r/s", "40"), "other": ("20r/s", "100")}


def test_image_is_the_web_base_pinned_by_digest():
    base = re.findall(r"^FROM (\S+)", (ROOT / "web/Dockerfile").read_text(), re.M)[-1].split("@")[0]
    image = re.search(r"image: (\S+)", SERVICE).group(1)
    assert re.fullmatch(re.escape(base) + r"@sha256:[0-9a-f]{64}", image), (base, image)


def test_service_is_hardened_and_publishes_nothing():
    for wanted in ("<<: *hardened", "read_only: true", "networks: [limit_net]",
                   "./ratelimit/nginx.conf:/etc/nginx/nginx.conf:ro"):
        assert wanted in SERVICE
    assert "ports:" not in SERVICE


def test_shipped_limits():
    zones = {name: rate for name, rate in re.findall(r"zone=(\w+):\w+\s+rate=(\w+/\w);", CONF)}
    bursts = dict(re.findall(r"limit_req zone=(\w+) burst=(\d+) nodelay;", CONF))
    assert {k: (zones.get(k), bursts.get(k)) for k in LIMITS} == LIMITS
    assert "limit_req_status 429;" in CONF and "Retry-After" in CONF


def test_keys_are_the_client_address_only():
    maps = re.findall(r"map \$auth_class \$\w+_key\s*\{([^}]*)\}", CONF)
    assert len(maps) == 4
    for body in maps:
        assert re.fullmatch(r'\s*default "";\s*\w+ \$binary_remote_addr;\s*', body), body
    assert re.findall(r"limit_req_zone (\S+)", CONF) == [
        "$login_key", "$register_key", "$reset_key", "$other_key", "$binary_remote_addr", "$binary_remote_addr"]


def test_locations_that_limit_do_not_answer_with_return():
    for body in re.findall(r"location = /check/\w+ \{([^}]*)\}", CONF):
        assert "empty_gif;" in body and "return" not in body


def classify(method, target):
    """The class the shipped map gives a /auth request (nginx `~*` is a case-insensitive regex, first match wins)."""
    for pattern, name in re.findall(r'"~\*(.+?)" (\w+);', CONF):
        if re.search(pattern, f"{method}:{target}", re.I):
            return name
    return "other"


BASE = "/auth/realms/corroborate"


@pytest.mark.parametrize("method,target,expected", [
    ("POST", f"{BASE}/login-actions/authenticate?session_code=x", "login"),
    ("POST", f"{BASE}/login-actions/authenticate/", "login"),
    ("POST", f"{BASE}/protocol/openid-connect/token", "login"),
    ("POST", f"{BASE}/login-actions/registration?execution=x", "register"),
    ("POST", f"{BASE}/login-actions/reset-credentials", "reset"),
    ("POST", f"{BASE}/login-actions/required-action?execution=x", "reset"),
    ("POST", f"{BASE}/login-actions/registration?x=/login-actions/authenticate", "register"),
    ("GET", f"{BASE}/login-actions/authenticate", "other"),
    ("GET", "/auth/resources/a.css", "other"),
])
def test_request_classes(method, target, expected):
    assert classify(method, target) == expected


def test_relaxed_copy_differs_only_in_the_numbers():
    def shape(text):
        lines = [x for x in text.splitlines() if not x.startswith("# Test-only copy")]
        return re.sub(r"(rate=)\d+r/[ms]|(burst=)\d+", r"\1\2N", "\n".join(lines))

    relaxed = (ROOT / "tests/stack/relaxed-ratelimit.conf").read_text()
    assert shape(relaxed) == shape(CONF)
    assert set(re.findall(r"rate=(\w+/\w);", relaxed)) == {"1000r/s"}


def test_a_limited_request_says_what_to_do():
    assert re.search(r'location @limited \{[^}]*Retry-After[^}]*return 429 "Too many requests\.', CONF)
