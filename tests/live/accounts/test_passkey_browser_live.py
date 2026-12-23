"""Passkey enrolment and login in a real browser with a virtual authenticator and certificate validation on."""
import json
from pathlib import Path

import pytest

from flows import REALM
from stacklib import docker

HERE = Path(__file__).resolve().parent


@pytest.fixture(scope="module")
def browser_image(stack):
    tag = f"{stack.name}-browser"
    docker("build", "-q", "-t", tag, str(HERE / "browser"), timeout=900)
    yield tag
    docker("image", "rm", tag, check=False)


def test_passkey_enrol_and_login(stack, accounts, kcadm, browser_image):
    user = accounts.create("pk")
    env = {"EDGE_URL": stack.url, "EDGE_HOST": stack.host, "EDGE_IP": stack.resolve_ip, "ACCOUNT": user["name"],
           "PASSWORD": user["password"]}
    args = [a for k, v in env.items() for a in ("-e", f"{k}={v}")]
    run = docker("run", "--rm", "--network", "host", "-v", f"{stack.ca}:/ca.crt:ro", *args, browser_image,
                 check=False, timeout=300)
    lines = [line for line in run.stdout.splitlines() if line.startswith("RESULT ")]
    assert lines, run.stderr.replace(user["password"], "***")[-2000:]
    result = json.loads(lines[-1][7:])
    assert result == {"password_login": 200, "credentials": 1, "signed_out": 401, "passkey_login": 200,
                      "unverified_login": 401}, result
    types = [c["type"] for c in kcadm.json("get", f"users/{user['id']}/credentials", "-r", REALM)]
    assert "webauthn-passwordless" in types, types
