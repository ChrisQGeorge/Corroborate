"""The running Keycloak is the pinned version and has exactly the reviewed set of features enabled.

    tests/stack/run-live.sh tests/stack/test_keycloak_version_live.py
"""
import re
import time

import pytest

from stacklib import docker

VERSION = "26.8.4"
# serverinfo names without the version suffix. A new default feature fails here until it is reviewed.
ENABLED = {
    "account", "account-api", "admin-api", "admin", "client-policies", "hostname", "http-client", "log-mdc", "login",
    "login-failures", "opentelemetry", "par", "passkeys", "persistent-user-sessions", "recovery-codes",
    "rolling-updates", "step-up-authentication", "update-email", "user-event-metrics", "web-authn",
}


def _plain(name):
    return re.sub(r"_V\d+$", "", name).lower().replace("_", "-")


@pytest.fixture(scope="module")
def serverinfo(kcadm):
    return kcadm.json("get", "serverinfo")


def test_keycloak_version(serverinfo):
    assert serverinfo["systemInfo"]["version"] == VERSION


def test_enabled_features_are_the_reviewed_set(serverinfo):
    on = {_plain(f["name"]) for f in serverinfo["features"] if f["enabled"]}
    assert on == ENABLED, f"not reviewed: {sorted(on - ENABLED)}, off: {sorted(ENABLED - on)}"


def test_boot_log_has_no_feature_warning(stack):
    log = stack.compose("logs", "--no-color", "keycloak").stdout
    bad = [line for line in log.splitlines()
           if "org.keycloak.common.Profile" in line and ("WARN" in line or "ERROR" in line)]
    assert not bad, bad
    assert "Invalid value for option '--features" not in log


def test_healthy_means_the_realm_is_served(stack, edge_client):
    """Startup order relies on the health state: the first request after it must not meet a server still starting."""
    stack.compose("restart", "keycloak")
    cid = stack.compose("ps", "-q", "keycloak").stdout.strip()
    deadline = time.monotonic() + 180
    while docker("inspect", "-f", "{{.State.Health.Status}}", cid).stdout.strip() != "healthy":
        assert time.monotonic() < deadline, "keycloak did not become healthy"
        time.sleep(0.2)
    assert edge_client.get("/auth/realms/corroborate/.well-known/openid-configuration").status_code == 200
