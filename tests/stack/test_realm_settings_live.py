"""Realm settings as the running server applies them (design 04): password list, profile fields, event retention,
client grants, mail listener and re-authentication windows.

    tests/stack/run-live.sh tests/stack/test_realm_*_live.py
"""
import re
import time

import pytest

from flows import (REALM, account_api, account_tokens, action_page, app_login, go, mail_to, me, new_name,
                   new_password, register, set_password, signed_in, wait_mail)
from ops_login import totp
from realm_fixtures import accounts, browser, required_action  # noqa: F401

BREACHED = "password1234"
REFUSED = "invalidPasswordBlacklistedMessage"
REFUSED_TEXT = r"(?i)blacklisted|too common|invalid password"
REAUTH_ACTIONS = ("CONFIGURE_TOTP", "UPDATE_PASSWORD", "UPDATE_EMAIL", "webauthn-register",
                  "webauthn-register-passwordless", "delete_credential")


# ---- breached passwords -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("password", [BREACHED, BREACHED.upper(), "PassWord1234"])
def test_listed_password_is_refused_at_registration(browser, mailpit, accounts, password):
    client, name = browser(), new_name("reg")
    _, page = register(client, mailpit, name)
    try:
        refused = set_password(client, page, password)
        assert refused.form("kc-passwd-update-form"), "the listed password was accepted"
        assert re.search(REFUSED_TEXT, refused.text)
        assert me(client) == 401
        done = set_password(client, refused, new_password())
        assert me(client) == 200, (done.status, done.url.split("?")[0])
    finally:
        accounts.made.append(accounts.find(name)["id"])


def test_listed_password_is_refused_at_change(browser, accounts):
    user = accounts.create()
    client = signed_in(browser(), user["name"], user["password"])
    page = set_password(client, action_page(client, "UPDATE_PASSWORD"), BREACHED.upper())
    assert page.form("kc-passwd-update-form") and re.search(REFUSED_TEXT, page.text)
    other = browser()
    signed_in(other, user["name"], user["password"])  # unchanged


def test_listed_password_is_refused_by_the_admin_api(accounts):
    user = accounts.create()
    out = accounts.kcadm.stack.exec(
        "keycloak", "/opt/keycloak/bin/kcadm.sh", "update", f"users/{user['id']}/reset-password", "-r", REALM, "-n",
        "-s", "type=password", "-s", f"value={BREACHED}", "-s", "temporary=false",
        "--config", accounts.kcadm.config, check=False)
    assert out.returncode != 0 and re.search(REFUSED_TEXT, out.stderr + out.stdout), out.stderr


# ---- user profile -------------------------------------------------------------------------------------------------
def test_registration_and_account_api_have_no_name_fields(browser, mailpit, accounts, kcadm):
    client, name = browser(), new_name("prof")
    form, page = register(client, mailpit, name, extra={"firstName": "Given", "lastName": "Family", "pseudonym": "alias"})
    try:
        names = form.input_names()
        assert {"username", "email"} <= names and not names & {"firstName", "lastName"}, names
        set_password(client, page, new_password())
        token = account_tokens(client)["access_token"]
        account = account_api(client, token, "GET", "/?userProfileMetadata=true").json()
        fields = {a["name"] for a in account["userProfileMetadata"]["attributes"]}
        assert fields == {"username", "email", "pseudonym"}
        body = {**account, "firstName": "Given", "lastName": "Family",
                "attributes": {"pseudonym": ["second-alias"], "resetNotBefore": ["0"], "extra": ["x"]}}
        body.pop("userProfileMetadata")
        account_api(client, token, "POST", "/", json=body)
        stored = accounts.representation(accounts.find(name)["id"])
        assert not stored.get("firstName") and not stored.get("lastName"), stored
        attributes = stored.get("attributes") or {}
        assert "extra" not in attributes and attributes.get("resetNotBefore") != ["0"], attributes
    finally:
        accounts.made.append(accounts.find(name)["id"])


def test_pseudonym_is_optional_and_bounded(browser, accounts):
    user = accounts.create()
    client = signed_in(browser(), user["name"], user["password"])
    token = account_tokens(client)["access_token"]
    base = account_api(client, token, "GET", "/").json()
    base.pop("userProfileMetadata", None)
    for value, status in (("ab", 400), ("x" * 41, 400), ("abc", 204)):
        response = account_api(client, token, "POST", "/", json={**base, "attributes": {"pseudonym": [value]}})
        assert response.status_code == status, (value, response.status_code, response.text[:200])


def test_import_kept_the_server_defaults(kcadm):
    components = kcadm.json("get", "components", "-r", REALM)
    types = [c["providerType"].rsplit(".", 1)[-1] for c in components]
    assert types.count("KeyProvider") >= 4, types
    assert "ClientRegistrationPolicy" in types, types


# ---- events, clients, listener ------------------------------------------------------------------------------------
def test_login_events_are_kept_for_seven_days(kcadm):
    config = kcadm.json("get", "events/config", "-r", REALM)
    assert config["eventsEnabled"] is True and config["eventsExpiration"] == 604800
    assert set(config["eventsListeners"]) == {"jboss-logging", "email", "corroborate-account-events"}


def test_password_grant_is_refused_on_the_public_token_endpoint(browser, accounts, kcadm):
    user = accounts.create()
    enabled = [c["clientId"] for c in kcadm.json("get", "clients", "-r", REALM) if c.get("directAccessGrantsEnabled")]
    assert enabled == []
    response = browser().post(f"/auth/realms/{REALM}/protocol/openid-connect/token", data={
        "grant_type": "password", "client_id": "admin-cli", "username": user["name"], "password": user["password"]})
    assert response.status_code in (400, 401) and "access_token" not in response.text, response.text[:200]


def test_failed_login_sends_no_mail_to_the_user(browser, mailpit, accounts, kcadm):
    user = accounts.create()
    app_login(browser(), user["name"], "wrong-" + new_password())
    events = kcadm.json("get", "events", "-r", REALM, "-q", "type=LOGIN_ERROR", "-q", f"user={user['id']}")
    assert events, "the failed login left no event"
    time.sleep(3)
    assert mail_to(mailpit, user["email"]) == []


# ---- re-authentication --------------------------------------------------------------------------------------------
def test_sensitive_actions_were_imported_with_a_five_minute_window(kcadm):
    actions = {a["alias"]: a for a in kcadm.json("get", "authentication/required-actions", "-r", REALM)}
    for alias in REAUTH_ACTIONS:
        assert actions[alias]["enabled"], alias
        assert (actions[alias].get("config") or {}).get("max_auth_age") == "300", alias


@pytest.mark.parametrize("action,form", [("UPDATE_PASSWORD", "kc-passwd-update-form"),
                                         ("UPDATE_EMAIL", "kc-update-email-form")])
def test_an_older_session_must_authenticate_again(browser, accounts, required_action, action, form):
    user = accounts.create()
    client = signed_in(browser(), user["name"], user["password"])
    required_action(action, 5)
    assert action_page(client, action).form(form), "a fresh login should not be asked again"
    time.sleep(7)
    page = action_page(client, action)
    assert page.form("kc-form-login") and not page.form(form), (page.status, page.url.split("?")[0])


def test_removing_a_credential_needs_authentication_and_notifies(browser, mailpit, accounts, required_action, kcadm):
    user = accounts.create()
    kcadm.run("update", f"users/{user['id']}", "-r", REALM, "-s", "requiredActions=[\"CONFIGURE_TOTP\"]")
    client = browser()
    page = app_login(client, user["name"], user["password"])
    secret = re.search(r'name="totpSecret"[^>]*value="([^"]+)"', page.text).group(1)
    go(client, page.form("kc-totp-settings-form"), {"totp": totp(secret), "totpSecret": secret, "userLabel": "test"})
    assert me(client) == 200
    wait_mail(mailpit, user["email"])
    mailpit.clear()
    otp = next(c for c in kcadm.json("get", f"users/{user['id']}/credentials", "-r", REALM) if c["type"] == "otp")
    action = f"delete_credential:{otp['id']}"
    required_action("delete_credential", 5)
    time.sleep(7)
    page = action_page(client, action)
    assert page.form("kc-form-login"), (page.status, page.url.split("?")[0])
    required_action("delete_credential", 300)
    page = action_page(client, action)
    confirm = page.form("kc-delete-credential-form") or re.search(r'<form[^>]*action="([^"]+)"', page.text).group(1)
    go(client, confirm.replace("&amp;", "&"), {"accept": "Delete"})
    assert not [c for c in kcadm.json("get", f"users/{user['id']}/credentials", "-r", REALM) if c["type"] == "otp"]
    mail = wait_mail(mailpit, user["email"])[0]
    assert re.search(r"(?i)remov|delet", mail["Subject"] + mail["Text"]), mail["Subject"]
