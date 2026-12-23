"""Password change, reset and email change on a running instance: notices, link lifetime and the sessions that end.

    tests/stack/run-live.sh tests/stack/test_realm_recovery_live.py
"""
import json
import time

import pytest

from flows import (REALM, account_api, account_tokens, action_link, action_page, app_login, email_of, follow_action_link, go,
                   mail_to, me, new_name, new_password, request_reset, set_password, signed_in, wait_mail)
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
