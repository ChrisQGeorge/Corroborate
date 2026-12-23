"""Safety rules of the stack helper that need no docker."""
import pytest

import stacklib


@pytest.mark.parametrize("name", ["corroborate", "corroborate-dev", "cbtest-", "cbtest-A", "xcbtest-a", "cbtest-a\n"])
def test_non_test_project_names_are_refused(name):
    with pytest.raises(stacklib.StackError):
        stacklib.check_name(name)


def test_down_refuses_the_development_project():
    with pytest.raises(stacklib.StackError, match="refusing project name"):
        stacklib.down("corroborate")


def test_down_removes_nothing_without_an_instance_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("STACK_BASE", str(tmp_path))
    with pytest.raises(stacklib.StackError, match="nothing removed"):
        stacklib.down("cbtest-unknown")


def cfg(**service):
    return {"name": "cbtest-a", "services": {"caddy": service},
            "volumes": {"v": {"name": "cbtest-a_v"}}, "networks": {"n": {"name": "cbtest-a_n"}}}


def check(config, tmp_path):
    stacklib.check_config(config, "cbtest-a", "127.0.0.1", {40000}, tmp_path)


def test_private_config_is_accepted(tmp_path):
    check(cfg(ports=[{"host_ip": "127.0.0.1", "published": "40000"}]), tmp_path)


@pytest.mark.parametrize("change", [
    {"ports": [{"host_ip": "127.0.0.1", "published": "8443"}]},
    {"ports": [{"published": "40000"}]},
    {"container_name": "fixed"},
    {"network_mode": "host"},
])
def test_unsafe_service_is_refused(change, tmp_path):
    with pytest.raises(stacklib.StackError):
        check(cfg(**change), tmp_path)


@pytest.mark.parametrize("section,spec", [
    ("volumes", {"name": "corroborate_keycloak_db"}),
    ("networks", {"name": "shared", "external": True}),
    ("secrets", {"file": "/elsewhere/secrets/dev/kc_admin_password"}),
])
def test_shared_resource_is_refused(section, spec, tmp_path):
    bad = cfg()
    bad[section] = {"x": spec}
    with pytest.raises(stacklib.StackError):
        check(bad, tmp_path)
