"""Fixtures shared by the realm live tests."""
import json

import pytest

from flows import REALM, Accounts


@pytest.fixture
def accounts(kcadm):
    made = Accounts(kcadm)
    yield made
    made.cleanup()


@pytest.fixture
def browser(edge_client_factory):
    """browser() -> a new client with its own cookie jar."""
    return edge_client_factory


@pytest.fixture
def realm_setting(kcadm):
    """realm_setting(key=value, ...) changes realm settings for one test and restores them."""
    previous = {}

    def change(**values):
        current = kcadm.json("get", f"realms/{REALM}")
        for key in values:
            previous.setdefault(key, current[key])
        kcadm.run("update", f"realms/{REALM}", *[a for k, v in values.items() for a in ("-s", f"{k}={v}")])

    yield change
    if previous:
        kcadm.run("update", f"realms/{REALM}", *[a for k, v in previous.items() for a in ("-s", f"{k}={v}")])


@pytest.fixture
def required_action(kcadm):
    """required_action(alias, max_auth_age) shortens the re-authentication window for one test."""
    previous = {}

    def change(alias: str, max_auth_age: int):
        path = f"authentication/required-actions/{alias}"
        current = kcadm.json("get", path, "-r", REALM)
        previous.setdefault(alias, current)
        updated = {**current, "config": {**(current.get("config") or {}), "max_auth_age": str(max_auth_age)}}
        kcadm.run("update", path, "-r", REALM, "-f", "-", input=json.dumps(updated))
        read = kcadm.json("get", path, "-r", REALM)
        assert (read.get("config") or {}).get("max_auth_age") == str(max_auth_age), read

    yield change
    for alias, original in previous.items():
        kcadm.run("update", f"authentication/required-actions/{alias}", "-r", REALM, "-f", "-",
                  input=json.dumps(original))
