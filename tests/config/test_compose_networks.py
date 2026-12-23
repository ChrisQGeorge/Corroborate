"""Network membership of the compose stack, per environment: one network per link between services.

Only the edge shares a network with the api, so only the edge can send it identity headers. A new service or network is
added to the tables below. Input: `docker compose config --format json` per environment, written to
$COMPOSE_RENDERED_DIR by tests/scripts/static/compose.sh. Without that variable the same script is run to render;
a missing input is a failure, never a skip.
tests/stack/test_network_isolation_live.py imports the tables and probes a running instance against them.
"""
import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(os.environ.get("REPO_ROOT", Path(__file__).resolve().parents[2]))
ENVS = ["dev", "staging", "prod"]

COMMON = {
    "edge": {"caddy"},
    "web_net": {"caddy", "web"},
    "api_net": {"caddy", "api"},
    "auth_net": {"caddy", "oauth2-proxy", "keycloak"},
    "logs_net": {"keycloak", "victorialogs"},
    "alerting_net": {"victorialogs", "vmalert", "alertmanager"},
    "db_net": {"keycloak", "keycloak-db"},
    "session_net": {"oauth2-proxy", "valkey"},
    "limit_net": {"caddy", "ratelimit"},
}
MEMBERS = {
    "dev": {**COMMON, "mail_net": {"keycloak", "mailpit", "alertmanager"}, "mail_ui": {"mailpit"}},
    "staging": {**COMMON, "egress": {"keycloak"}, "alert_egress": {"alertmanager"}},
    "prod": {**COMMON, "egress": {"keycloak"}, "alert_egress": {"alertmanager"}},
}
EXTERNAL = {"edge", "mail_ui", "egress", "alert_egress"}  # every other network is internal: true
PUBLISHERS = {"dev": {"caddy", "mailpit"}, "staging": {"caddy"}, "prod": {"caddy"}}


@pytest.fixture(scope="session")
def rendered(tmp_path_factory):
    out = os.environ.get("COMPOSE_RENDERED_DIR")
    if not out:
        out = str(tmp_path_factory.mktemp("compose"))
        subprocess.run([str(ROOT / "tests/scripts/static/compose.sh"), "--render", out], check=True)
    return {e: json.loads((Path(out) / f"compose-{e}.json").read_text()) for e in ENVS}


@pytest.fixture(params=ENVS)
def env(request):
    return request.param


@pytest.fixture
def cfg(rendered, env):
    return rendered[env]


def test_network_membership_is_exact(env, cfg):
    actual = {}
    for service, spec in cfg["services"].items():
        for network in spec.get("networks") or {}:
            actual.setdefault(network, set()).add(service)
    assert actual == MEMBERS[env]
    assert set(cfg["networks"]) == set(MEMBERS[env])
    assert set(cfg["services"]) == set().union(*MEMBERS[env].values()), "every service is on a listed network"


def test_only_publishing_and_egress_networks_leave_the_host(env, cfg):
    external = {name for name, spec in cfg["networks"].items() if not (spec or {}).get("internal")}
    assert external == EXTERNAL & set(MEMBERS[env])


def test_only_the_edge_publishes_ports(env, cfg):
    assert {s for s, spec in cfg["services"].items() if spec.get("ports")} == PUBLISHERS[env]


def test_operator_listener_is_published_on_the_loopback_address_only(cfg):
    ports = [p for p in cfg["services"]["caddy"]["ports"] if p["target"] == 8081]
    assert [p.get("host_ip") for p in ports] == ["127.0.0.1"]
    assert not [s for s, spec in cfg["services"].items() for p in spec.get("ports") or []
                if s != "caddy" and p["target"] == 8081]


def test_no_service_bypasses_the_networks(cfg):
    found = [f"{s}: {k}" for s, spec in cfg["services"].items()
             for k in ("network_mode", "extra_hosts", "links", "external_links") if spec.get(k)]
    assert found == []
