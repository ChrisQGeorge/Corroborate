"""Temporary lockout after five failed logins, and its release."""
import time

from flows import REALM, app_login, me
from pages import login_response, visible_error

SPACING = 1.2  # above quickLoginCheckMilliSeconds, so only the failure count matters


def fail(client, user, times):
    for _ in range(times):
        login_response(client, user["name"], "wrong-password-value")
        time.sleep(SPACING)


def signs_in(browser, user) -> bool:
    client = browser()
    app_login(client, user["name"], user["password"])
    return me(client) == 200


def locked(kcadm, user) -> bool:
    return kcadm.json("get", f"attack-detection/brute-force/users/{user['id']}", "-r", REALM)["disabled"]


def test_four_failures_do_not_lock(browser, accounts, kcadm):
    user = accounts.create("four")
    fail(browser(), user, 4)
    assert not locked(kcadm, user)
    assert signs_in(browser, user)


def test_lockout_after_five_and_release(browser, accounts, kcadm):
    user = accounts.create("lock")
    client = browser()
    wrong = visible_error(login_response(client, user["name"], "wrong-password-value").text)
    time.sleep(SPACING)
    fail(client, user, 4)
    started = time.monotonic()
    assert locked(kcadm, user)
    refused = login_response(browser(), user["name"], user["password"])
    assert refused.status_code == 200, "the correct password was accepted while locked"
    assert visible_error(refused.text) == wrong, "the page tells a locked account from a wrong password"
    assert not signs_in(browser, user)
    time.sleep(max(0, 62 - (time.monotonic() - started)))  # waitIncrementSeconds = 60
    assert signs_in(browser, user), "the lock was not released"
