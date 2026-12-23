"""Response times of the credential POST and the reset POST for existing and unknown identifiers.

Run on an idle host with relaxed edge limits. These tests are not part of the gating groups: see README.md.
"""
import json
import secrets
import time

import pytest

from flows import REALM, new_name, new_password, email_of
from pages import login_response, reset_form
from timing import judge, schedule


def bulk_accounts(kcadm, count: int) -> list:
    """Accounts created in one partial import (the admin API hashes each password with the current policy).

    They are not deleted one by one: that takes minutes, and the instance is discarded after the group."""
    password = new_password()
    names = [new_name("tm") for _ in range(count)]
    users = [{"username": n, "email": email_of(n), "emailVerified": True, "enabled": True,
              "credentials": [{"type": "password", "value": password, "temporary": False}]} for n in names]
    out = kcadm.run("create", "partialImport", "-r", REALM, "-s", "ifResourceExists=FAIL", "-o", "-f", "-",
                    input=json.dumps({"ifResourceExists": "FAIL", "users": users}))
    result = json.loads(out)
    assert result["added"] == count, result
    return names


def lockouts(kcadm, since_ms: float) -> list:
    found = kcadm.json("get", "events", "-r", REALM, "-q", "type=USER_DISABLED_BY_TEMPORARY_LOCKOUT", "-q", "max=500")
    return [e for e in found if e["time"] >= since_ms]


@pytest.mark.parametrize("form", ["username", "email"])
def test_login_timing_uniform(browser, kcadm, form):
    pools = {arm: bulk_accounts(kcadm, 75) for arm in ("existing", "control")}
    seed = secrets.randbelow(10**6)
    client, times, used, last = browser(), {a: [] for a in ("existing", "unknown", "control")}, {}, {}
    wrong, started = "wrong-" + new_password(), time.time() * 1000
    for arm, counted in schedule(seed):
        if arm == "unknown":
            name = new_name("tm")
        else:
            i = used[arm] = used.get(arm, -1) + 1
            name = pools[arm][i % len(pools[arm])]
            time.sleep(max(0, 1.1 - (time.monotonic() - last.get(name, 0))))
        identifier = email_of(name) if form == "email" else name
        response = login_response(client, identifier, wrong)
        last[name] = time.monotonic()
        assert response.status_code == 200
        if counted:
            times[arm].append(response.elapsed.total_seconds() * 1000)
    assert max(used.values()) < 4 * 75, "more than four failures on one account"
    assert lockouts(kcadm, started) == [], "a lockout happened during the measurement"
    report = judge(f"login/{form}", seed, times)
    if report["verdict"] == "inconclusive":
        pytest.skip(f"inconclusive: {report}")
    assert report["verdict"] == "pass", report


@pytest.fixture(scope="module")
def reset_pools(kcadm):
    return {arm: bulk_accounts(kcadm, 225) for arm in ("existing", "control")}


def test_reset_request_timing(browser, mailpit, reset_pools):
    """One request per account and run; the server sends at most one reset mail per account in 30 s."""
    seed = secrets.randbelow(10**6)
    client, times, used = browser(), {a: [] for a in ("existing", "unknown", "control")}, {}
    mailpit.clear()
    for arm, counted in schedule(seed):
        if arm == "unknown":
            name = new_name("tm")
        else:
            i = used[arm] = used.get(arm, -1) + 1
            name = reset_pools[arm][i % len(reset_pools[arm])]
        action = reset_form(client)
        response = client.post(action, data={"username": name})
        assert response.status_code in (200, 302)
        if counted:
            times[arm].append(response.elapsed.total_seconds() * 1000)
    assert mailpit.messages(), "no reset mail was sent: the existing arm did not send"
    report = judge("reset", seed, times, floor_ms=2.0)  # the request has a fixed minimum time
    if report["verdict"] == "inconclusive":
        pytest.skip(f"inconclusive: {report}")
    assert report["verdict"] == "pass", report
