"""Reachability between the containers of a running instance matches the network tables.

Each probe runs in a throwaway container that joins the source service's network namespace, using the edge image
(pinned in the compose file, has nc and getent), so no service needs its own tools. A pair must connect if and only
if the two share a network in tests/config/test_compose_networks.py. Addresses come from `docker inspect`: a name
that does not resolve proves nothing by itself.
"""
import json
import sys
from pathlib import Path

import pytest

from stacklib import docker, render

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config"))
from test_compose_networks import MEMBERS  # noqa: E402

TARGETS = {"api": 8000, "web": 8080, "keycloak-db": 5432, "valkey": 6379, "keycloak": 8080, "oauth2-proxy": 4180}
SERVICES = sorted(set().union(*MEMBERS["dev"].values()))
OUTSIDE_API = [s for s in SERVICES if s not in MEMBERS["dev"]["api_net"]]
# Links the application needs. Without them every "cannot connect" result would be vacuous.
REQUIRED = [("caddy", "api"), ("caddy", "web"), ("caddy", "keycloak"), ("caddy", "oauth2-proxy"),
            ("keycloak", "keycloak-db"), ("oauth2-proxy", "valkey"), ("oauth2-proxy", "keycloak")]


def shares_network(a, b):
    return any(a in members and b in members for members in MEMBERS["dev"].values())


@pytest.fixture(scope="module")
def containers(stack):
    """service -> (container id, IPv4 addresses)."""
    found = {}
    for service in render(stack)["services"]:
        cid = stack.compose("ps", "-q", service).stdout.strip()
        assert cid, f"{service} is not running"
        info = json.loads(docker("inspect", cid).stdout)[0]
        ips = sorted(n["IPAddress"] for n in info["NetworkSettings"]["Networks"].values() if n["IPAddress"])
        found[service] = (cid, ips)
    assert sorted(found) == SERVICES, "a new service must be added to the network tables"
    return found


@pytest.fixture(scope="module")
def reach(stack, containers):
    """source -> {"open": targets with at least one address accepting TCP, "names": targets that resolve}."""
    image = render(stack)["services"]["caddy"]["image"]
    result = {}
    for source, (cid, _) in containers.items():
        lines = []
        for target, port in TARGETS.items():
            if target == source:
                continue
            lines += [f"(nc -z -w3 {ip} {port} </dev/null >/dev/null 2>&1 && echo open {target}) &"
                      for ip in containers[target][1]]
            lines.append(f"(getent hosts {target} >/dev/null 2>&1 && echo names {target}) &")
        script = "\n".join([*lines, "wait", "echo done x"])
        out = docker("run", "--rm", "--network", f"container:{cid}", "--cap-drop", "ALL", "--read-only",
                     "--entrypoint", "sh", image, "-c", script, timeout=120).stdout.split("\n")
        assert "done x" in out, f"probe from {source} did not finish"
        result[source] = {kind: {line.split()[1] for line in out if line.startswith(kind + " ")}
                          for kind in ("open", "names")}
    return result


@pytest.mark.parametrize("source,target", REQUIRED)
def test_required_link_connects(reach, source, target):
    assert target in reach[source]["names"]
    assert target in reach[source]["open"]


@pytest.mark.parametrize("source", OUTSIDE_API)
def test_only_the_edge_reaches_the_api(reach, containers, source):
    assert containers["api"][1], "no api address to probe"
    assert "api" not in reach[source]["names"], f"{source} resolves api"
    assert "api" not in reach[source]["open"], f"{source} connects to api:8000 by address"


def test_reachability_matches_network_membership(reach):
    wrong = [f"{source} -> {target}: {'connects' if target in reach[source]['open'] else 'cannot connect'}"
             for source in SERVICES for target in TARGETS
             if source != target and (target in reach[source]["open"]) != shares_network(source, target)]
    assert wrong == []
