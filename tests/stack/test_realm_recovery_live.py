"""Password change, reset and email change on a running instance: notices, link lifetime and the sessions that end.

    tests/stack/run-live.sh tests/stack/test_realm_recovery_live.py
"""
import json
import re
import statistics
import time

import pytest

from flows import (REALM, account_api, account_tokens, action_link, action_page, app_login, email_of, follow_action_link, go,
                   mail_to, me, new_name, new_password, request_reset, set_password, signed_in, wait_mail, app_login_page)
from ops_login import totp
from realm_fixtures import accounts, browser, realm_setting  # noqa: F401

COOLDOWN = 31  # seconds between two reset mails to one account (server default 30)
CHANGED = "The email address of your account was changed"


def reset_link(browser, mailpit, user, requester=None) -> str:
    before = len(mail_to(mailpit, user["email"]))
    request_reset(requester or browser(), user["name"])
    return action_link(wait_mail(mailpit, user["email"], before + 1)[-1])


def opens_password_form(client, link) -> bool:
    return follow_action_link(client, link).form("kc-passwd-update-form") is not None


def test_reset_link_works_once_and_ends_the_other_sessions(browser, mailpit, accounts):
    user = accounts.create()
    old = [signed_in(browser(), user["name"], user["password"]) for _ in range(2)]
    assert len(accounts.sessions(user["id"])) == 2
    client, password = browser(), new_password()
    link = reset_link(browser, mailpit, user, requester=client)
    set_password(client, follow_action_link(client, link), password)
    assert me(client) == 200
    assert len(accounts.sessions(user["id"])) == 1, "only the session made by the reset remains"
    assert not opens_password_form(browser(), link), "a used link opened the password form again"
    assert not opens_password_form(client, link)
    time.sleep(8)  # past the 5 s refresh interval of this instance
    assert [me(c) for c in old] == [401, 401]
    assert me(signed_in(browser(), user["name"], password)) == 200
    refused = browser()
    app_login(refused, user["name"], user["password"])
    assert me(refused) == 401, "the old password still works"


def test_a_used_link_is_refused_without_the_cutoff(browser, mailpit, accounts, kcadm):
    """Single use is the server's own rule: it holds even when the cutoff attribute is cleared."""
    user = accounts.create()
    client = browser()
    link = reset_link(browser, mailpit, user, requester=client)
    set_password(client, follow_action_link(client, link), new_password())
    representation = accounts.representation(user["id"])
    representation["attributes"] = {}
    kcadm.run("update", f"users/{user['id']}", "-r", REALM, "-f", "-", input=json.dumps(representation))
    assert not accounts.representation(user["id"]).get("attributes")
    assert not opens_password_form(browser(), link)


def test_a_newer_request_retires_the_older_link(browser, mailpit, accounts):
    user = accounts.create()
    older = reset_link(browser, mailpit, user)
    time.sleep(COOLDOWN)
    newer = reset_link(browser, mailpit, user)
    assert older != newer
    assert not opens_password_form(browser(), older)
    assert opens_password_form(browser(), newer)


@pytest.mark.parametrize("how", ["account action", "a second reset link"])
def test_a_password_change_retires_outstanding_links(browser, mailpit, accounts, how):
    user = accounts.create()
    outstanding = reset_link(browser, mailpit, user)
    time.sleep(2)
    client = signed_in(browser(), user["name"], user["password"])
    if how == "account action":
        set_password(client, action_page(client, "UPDATE_PASSWORD"), new_password())
    else:
        time.sleep(COOLDOWN)
        second, password = browser(), new_password()
        link = reset_link(browser, mailpit, user, requester=second)
        set_password(second, follow_action_link(second, link), password)
    assert not opens_password_form(browser(), outstanding)


def test_a_link_requested_after_a_change_works(browser, mailpit, accounts):
    user = accounts.create()
    client = signed_in(browser(), user["name"], user["password"])
    set_password(client, action_page(client, "UPDATE_PASSWORD"), new_password())
    time.sleep(1)
    assert opens_password_form(browser(), reset_link(browser, mailpit, user))


def test_reset_link_expires(browser, mailpit, accounts, realm_setting):
    user = accounts.create()
    realm_setting(actionTokenGeneratedByUserLifespan=5)
    link = reset_link(browser, mailpit, user)
    time.sleep(8)
    assert not opens_password_form(browser(), link)


def test_password_change_keeps_this_session_only_and_notifies(browser, mailpit, accounts):
    user = accounts.create()
    here = signed_in(browser(), user["name"], user["password"])
    there = signed_in(browser(), user["name"], user["password"])
    set_password(here, action_page(here, "UPDATE_PASSWORD"), new_password())  # "sign out other devices" not ticked
    assert len(accounts.sessions(user["id"])) == 1
    mail = wait_mail(mailpit, user["email"])[0]
    assert "password" in (mail["Subject"] + mail["Text"]).lower()
    time.sleep(8)
    assert me(there) == 401
    assert me(here) == 200, "the session that changed the password was ended"


def test_email_change_tells_the_old_address_once(browser, mailpit, accounts):
    user = accounts.create()
    client = signed_in(browser(), user["name"], user["password"])
    changed = email_of(new_name("moved"))
    form = action_page(client, "UPDATE_EMAIL").form("kc-update-email-form")
    go(client, form, {"email": changed})
    confirmation = wait_mail(mailpit, changed)[0]
    time.sleep(3)
    assert mail_to(mailpit, user["email"]) == [], "an unconfirmed change reached the old address"
    assert accounts.representation(user["id"])["email"] == user["email"]
    follow_action_link(client, action_link(confirmation))
    assert accounts.representation(user["id"])["email"] == changed
    notices = wait_mail(mailpit, user["email"])
    time.sleep(3)
    notices = mail_to(mailpit, user["email"])
    assert [m["Subject"] for m in notices] == [CHANGED]
    text = notices[0]["Text"]
    assert "http" not in text and "action-token" not in text
    assert changed not in text and changed[0] + "***@corroborate.test" in text


def test_account_api_cannot_change_the_email_directly(browser, accounts):
    user = accounts.create()
    client = signed_in(browser(), user["name"], user["password"])
    token = account_tokens(client)["access_token"]
    body = account_api(client, token, "GET", "/").json()
    body.pop("userProfileMetadata", None)
    account_api(client, token, "POST", "/", json={**body, "email": email_of(new_name("direct"))})
    assert accounts.representation(user["id"])["email"] == user["email"]


FLOOR = 0.2  # seconds the reset request takes at least


def reset_seconds(client, name: str) -> float:
    """Time of the reset POST alone."""
    login = app_login_page(client)
    action = go(client, login.link(r"login-actions/reset-credentials")).form("kc-reset-password-form")
    started = time.monotonic()
    response = client.post(action, data={"username": name})
    assert response.status_code in (200, 302)
    return time.monotonic() - started


def test_reset_request_takes_the_same_time_for_both_kinds_of_name(browser, accounts):
    pairs = [(accounts.create()["name"], new_name()) for _ in range(12)]
    times = {0: [], 1: []}
    for pair in pairs:
        for arm, name in enumerate(pair):
            times[arm].append(reset_seconds(browser(), name))
    assert min(times[0] + times[1]) >= FLOOR - 0.01, times
    assert abs(statistics.median(times[0]) - statistics.median(times[1])) < 0.02, times


def test_reset_request_does_not_wait_for_the_mail_server(browser, mailpit, accounts, stack):
    user = accounts.create()
    client = browser()
    stack.compose("pause", "mailpit")
    try:
        assert reset_seconds(client, user["name"]) < 3
    finally:
        stack.compose("unpause", "mailpit")


def test_recovery_by_mail_asks_for_the_existing_one_time_code(browser, mailpit, accounts):
    user = accounts.create("otp")
    client = signed_in(browser(), user["name"], user["password"])
    page = action_page(client, "CONFIGURE_TOTP")
    page = go(client, page.link(r"mode=manual"))
    secret = re.search(r'name="totpSecret"[^>]*value="([^"]+)"|value="([^"]+)"[^>]*name="totpSecret"', page.text)
    secret = secret.group(1) or secret.group(2)
    go(client, page.form("kc-totp-settings-form"), {"totp": totp(secret), "totpSecret": secret, "userLabel": "t"})
    other = browser()
    link = reset_link(browser, mailpit, user, requester=other)
    page = follow_action_link(other, link)
    page = set_password(other, page, new_password()) if page.form("kc-passwd-update-form") else page
    assert not page.form("kc-totp-settings-form"), "the mailed link offers to replace the one-time code"
    assert page.form("kc-otp-login-form"), (page.status, page.url.split("?")[0])
    assert me(other) == 401


def test_an_unconfirmed_email_change_does_not_block_sign_in(browser, mailpit, accounts):
    user = accounts.create("typo")
    client = signed_in(browser(), user["name"], user["password"])
    form = action_page(client, "UPDATE_EMAIL").form("kc-update-email-form")
    changed = email_of(new_name("mistyped"))
    go(client, form, {"email": changed})
    wait_mail(mailpit, changed)
    other = browser()
    page = app_login(other, user["name"], user["password"])
    assert not page.form("kc-update-email-form"), "sign-in is held on the email form"
    assert me(other) == 200
    assert accounts.representation(user["id"])["email"] == user["email"]
