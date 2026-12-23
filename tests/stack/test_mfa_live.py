"""Moderator and admin accounts sign in with a passkey only; ordinary accounts are not asked for one.

The passkey is `softauthn.Passkey`, a software authenticator that answers Keycloak's own WebAuthn pages. The instance
needs the short refresh interval:

    tests/stack/run-live.sh --file tests/stack/relaxed-limits.yml --file tests/stack/short-refresh.yml ...
"""
import json
import time
from urllib.parse import urlencode

import pytest

from flows import (REALM, account_url, action_link, action_page, app_login, app_login_page, authorize, follow_action_link,
                   go, me, new_name, new_password, email_of, set_password, signed_in, wait_mail)
from ops_login import totp
from realm_fixtures import accounts, browser  # noqa: F401
from softauthn import Passkey

ROLES = ["moderator", "admin"]
REFUSAL = "Sign in with a passkey."
REFRESH = 5


def grant(kcadm, user: dict, role: str) -> None:
    kcadm.run("add-roles", "-r", REALM, "--uusername", user["name"], "--rolename", role)


def enrol(client, user: dict) -> Passkey:
    """Signs in with the password and registers a passkey, as the account console does."""
    signed_in(client, user["name"], user["password"])
    passkey = Passkey(str(client.base_url).rstrip("/"))
    page = action_page(client, "webauthn-register-passwordless")
    action = page.form("register")
    assert action, f"no passkey registration form: {page.status} {page.url.split('?')[0]}"
    go(client, action, passkey.registration(page.text))
    return passkey


def passkey_login(client, passkey: Passkey, page=None, **faults):
    """Answers the passkey challenge of the login page. Returns (result page, posted fields, form action)."""
    page = page or app_login_page(client)
    action = page.form("webauth")
    assert action, f"no passkey form on the login page: {page.status} {page.url.split('?')[0]}"
    fields = passkey.assertion(page.text, **faults)
    return go(client, action, fields), fields, action


def assert_no_session(client, accounts, user: dict) -> None:
    assert me(client) == 401
    page, _ = authorize(client)
    assert "code=" not in page.url, "a single sign-on session exists"
    assert accounts.sessions(user["id"]) == []


def privileged(kcadm, browser, accounts, role: str, with_passkey: bool) -> tuple:
    """An account holding `role`, with no session left over from its preparation."""
    user = accounts.create(role[:3])
    passkey = enrol(browser(), user) if with_passkey else None
    grant(kcadm, user, role)
    return user, passkey


def passkeys_of(kcadm, user: dict) -> list:
    return [c for c in kcadm.json("get", f"users/{user['id']}/credentials", "-r", REALM)
            if c["type"] == "webauthn-passwordless"]


# ---- ordinary accounts ---------------------------------------------------------------------------------------------
def test_an_ordinary_account_is_not_asked_for_a_passkey(browser, accounts):
    user = accounts.create()
    client = browser()
    page = app_login(client, user["name"], user["password"])
    assert me(client) == 200
    assert REFUSAL not in page.text and not page.form("webauth") and not page.form("register")


def test_an_ordinary_account_can_enrol_and_use_a_passkey(browser, accounts, kcadm):
    user = accounts.create()
    passkey = enrol(browser(), user)
    assert len(passkeys_of(kcadm, user)) == 1
    client = browser()
    passkey_login(client, passkey)
    assert me(client) == 200
    assert client.get("/api/me").json()["id"] == user["id"]


# ---- privileged accounts -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("role", ROLES)
def test_password_login_without_a_passkey_is_refused(browser, accounts, kcadm, role):
    user, _ = privileged(kcadm, browser, accounts, role, with_passkey=False)
    client = browser()
    page = app_login(client, user["name"], user["password"])
    assert REFUSAL in page.text, (page.status, page.url.split("?")[0])
    assert not page.form("register"), "a password login must not offer to enrol a passkey"
    assert_no_session(client, accounts, user)
    assert passkeys_of(kcadm, user) == []


@pytest.mark.parametrize("role", ROLES)
def test_password_is_refused_and_the_passkey_accepted(browser, accounts, kcadm, role):
    user, passkey = privileged(kcadm, browser, accounts, role, with_passkey=True)
    refused = browser()
    assert REFUSAL in app_login(refused, user["name"], user["password"]).text
    assert_no_session(refused, accounts, user)
    client = browser()
    passkey_login(client, passkey)
    assert me(client) == 200
    assert client.get("/api/me").json()["id"] == user["id"]


def test_password_with_a_one_time_code_is_still_refused(browser, accounts, kcadm):
    user = accounts.create("otp")
    client = signed_in(browser(), user["name"], user["password"])
    page = action_page(client, "CONFIGURE_TOTP")
    page = go(client, page.link(r"mode=manual")) if page.link(r"mode=manual") else page
    secret = _hidden(page, "totpSecret")
    go(client, page.form("kc-totp-settings-form"), {"totp": totp(secret), "totpSecret": secret, "userLabel": "t"})
    grant(kcadm, user, "moderator")
    time.sleep(31)  # a code is accepted once; take the next one
    other = browser()
    page = app_login(other, user["name"], user["password"])
    action = page.form("kc-otp-login-form")
    assert action, "the second factor was not asked for"
    page = go(other, action, {"otp": totp(secret)})
    assert REFUSAL in page.text, (page.status, page.url.split("?")[0])
    assert_no_session(other, accounts, user)


def _hidden(page, name: str) -> str:
    import re
    found = re.search(rf'name="{name}"[^>]*value="([^"]+)"', page.text) or re.search(
        rf'value="([^"]+)"[^>]*name="{name}"', page.text)
    assert found, f"no {name} on {page.url.split('?')[0]}"
    return found.group(1)


@pytest.mark.parametrize("fault", ["no user verification", "another origin", "another key"])
def test_a_faulty_assertion_is_refused(browser, accounts, kcadm, fault):
    user, passkey = privileged(kcadm, browser, accounts, "moderator", with_passkey=True)
    faults = {"no user verification": {"user_verified": False},
              "another origin": {"origin": "https://elsewhere.test"},
              "another key": {"key": Passkey("unused").key}}[fault]
    client = browser()
    passkey_login(client, passkey, **faults)
    assert_no_session(client, accounts, user)


def test_a_replayed_assertion_is_refused(browser, accounts, kcadm):
    user, passkey = privileged(kcadm, browser, accounts, "moderator", with_passkey=True)
    first = browser()
    _, fields, _ = passkey_login(first, passkey)
    assert me(first) == 200
    for session in accounts.sessions(user["id"]):
        kcadm.run("delete", f"sessions/{session['id']}", "-r", REALM)
    client = browser()
    action = app_login_page(client).form("webauth")
    go(client, action, fields)
    assert me(client) == 401 and accounts.sessions(user["id"]) == []


# ---- granting a role -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["moderator", "admin", "group"])
def test_a_grant_ends_the_sessions_made_without_a_passkey(browser, accounts, kcadm, how):
    user = accounts.create("grant")
    clients = [signed_in(browser(), user["name"], user["password"], remember=r) for r in (False, True)]
    if how == "group":
        name = new_name("grp")
        kcadm.run("create", "groups", "-r", REALM, "-s", f"name={name}")
        group = kcadm.json("get", "groups", "-r", REALM, "-q", f"search={name}")[0]["id"]
    try:
        if how == "group":
            kcadm.run("add-roles", "-r", REALM, "--gid", group, "--rolename", "moderator")
            kcadm.run("update", f"users/{user['id']}/groups/{group}", "-r", REALM, "-n")
        else:
            grant(kcadm, user, how)
        assert accounts.sessions(user["id"]) == []
        for client in clients:
            page, _ = authorize(client)
            assert "code=" not in page.url, "the old session still signs in"
        time.sleep(REFRESH + 3)
        assert [me(c) for c in clients] == [401, 401]
    finally:
        if how == "group":
            kcadm.run("delete", f"groups/{group}", "-r", REALM, check=False)


def test_a_grant_ends_offline_sessions(browser, accounts, kcadm):
    user = accounts.create("off")
    client = browser()
    signed_in(client, user["name"], user["password"])
    page, verifier = authorize(client, scope="openid offline_access")
    code = page.url.split("code=")[1].split("&")[0]
    token_url = f"/auth/realms/{REALM}/protocol/openid-connect/token"
    response = client.post(token_url, data={"grant_type": "authorization_code", "client_id": "account-console",
                                            "code": code, "redirect_uri": account_url(client),
                                            "code_verifier": verifier})
    assert response.status_code == 200, response.text[:200]
    refresh = response.json()["refresh_token"]
    grant(kcadm, user, "moderator")
    response = client.post(token_url, data={"grant_type": "refresh_token", "client_id": "account-console",
                                            "refresh_token": refresh})
    assert response.status_code == 400, "an offline token made with a password survives the grant"


# ---- other ways in -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("extra", [{"prompt": "login"}, {"prompt": "none"}, {"prompt": "consent"},
                                   {"kc_action": "webauthn-register-passwordless"}, {"kc_action": "UPDATE_PASSWORD"},
                                   {"prompt": "create"}])
def test_authorization_parameters_do_not_skip_the_passkey(browser, accounts, kcadm, extra):
    user, _ = privileged(kcadm, browser, accounts, "moderator", with_passkey=False)
    client = browser()
    page, _ = authorize(client, **extra)
    action = page.form("kc-form-login")
    if action:
        page = go(client, action, {"username": user["name"], "password": user["password"], "credentialId": ""},
                  stop_at=account_url(client))
        assert REFUSAL in page.text
    assert_no_session(client, accounts, user)
    assert passkeys_of(kcadm, user) == []


def test_password_reset_is_refused(browser, accounts, kcadm, mailpit):
    user, passkey = privileged(kcadm, browser, accounts, "admin", with_passkey=True)
    client = browser()
    login = app_login_page(client)
    form = go(client, login.link(r"login-actions/reset-credentials"))
    go(client, form.form("kc-reset-password-form"), {"username": user["name"]})
    page = follow_action_link(client, action_link(wait_mail(mailpit, user["email"])[-1]))
    assert REFUSAL in page.text and not page.form("kc-passwd-update-form"), (page.status, page.url.split("?")[0])
    assert_no_session(client, accounts, user)
    assert REFUSAL in app_login(browser(), user["name"], user["password"]).text, "the password was changed"
    other = browser()
    passkey_login(other, passkey)
    assert me(other) == 200


def test_the_password_grant_refuses_privileged_accounts(browser, accounts, kcadm):
    """No shipped client allows the grant; the flow still refuses these accounts if one is ever enabled."""
    name, secret = new_name("cli"), new_password()
    kcadm.run("create", "clients", "-r", REALM, "-s", f"clientId={name}", "-s", "publicClient=true",
              "-s", "directAccessGrantsEnabled=true", "-s", "standardFlowEnabled=false")
    cid = kcadm.json("get", "clients", "-r", REALM, "-q", f"clientId={name}")[0]["id"]
    try:
        client = browser()

        def token(user):
            return client.post(f"/auth/realms/{REALM}/protocol/openid-connect/token", content=urlencode(
                {"grant_type": "password", "client_id": name, "username": user["name"], "password": user["password"]}),
                headers={"Content-Type": "application/x-www-form-urlencoded"})

        ordinary = accounts.create()
        assert token(ordinary).status_code == 200, "the control case must succeed"
        for role in ROLES:
            user, _ = privileged(kcadm, browser, accounts, role, with_passkey=False)
            response = token(user)
            assert response.status_code >= 400 and "access_token" not in response.text, response.status_code
    finally:
        kcadm.run("delete", f"clients/{cid}", "-r", REALM, check=False)


@pytest.mark.parametrize("actions", [["VERIFY_EMAIL"], ["UPDATE_PASSWORD"]])
def test_an_administrator_action_link_makes_no_session(browser, accounts, kcadm, mailpit, actions):
    user, _ = privileged(kcadm, browser, accounts, "moderator", with_passkey=False)
    kcadm.run("update", f"users/{user['id']}/execute-actions-email", "-r", REALM, "-n", "-b", json.dumps(actions))
    client = browser()
    page = follow_action_link(client, action_link(wait_mail(mailpit, user["email"])[-1]))
    if page.form("kc-passwd-update-form"):
        page = set_password(client, page, new_password())
    elif page.link(r"login-actions/(action-token|required-action)"):
        page = go(client, page.link(r"login-actions/(action-token|required-action)"))
    assert_no_session(client, accounts, user)


def test_a_verification_link_opened_after_a_grant_makes_no_session(browser, accounts, kcadm, mailpit):
    name = new_name("reg")
    client = browser()
    form = go(client, app_login_page(client).link(r"login-actions/registration"))
    page = go(client, form.form("kc-register-form"), {"username": name, "email": email_of(name)})
    link = action_link(wait_mail(mailpit, email_of(name))[0])
    uid = accounts.find(name)["id"]
    accounts.made.append(uid)
    user = {"id": uid, "name": name}
    grant(kcadm, user, "moderator")
    page = follow_action_link(client, link)
    if page.form("kc-passwd-update-form"):
        set_password(client, page, new_password())
    assert_no_session(client, accounts, user)


def test_a_pending_login_cannot_finish_after_a_grant(browser, accounts, kcadm):
    """The password step passed before the grant; the outstanding required action completes after it."""
    user = accounts.create("pend")
    kcadm.run("update", f"users/{user['id']}", "-r", REALM, "-s", 'requiredActions=["UPDATE_PASSWORD"]')
    client = browser()
    page = app_login(client, user["name"], user["password"])
    assert page.form("kc-passwd-update-form")
    grant(kcadm, user, "moderator")
    set_password(client, page, new_password())
    assert_no_session(client, accounts, user)


def test_a_login_begun_before_a_grant_cannot_add_a_passkey(browser, accounts, kcadm):
    """The password step passed before the grant; the registration page is submitted after it."""
    user = accounts.create("late")
    client = browser()
    signed_in(client, user["name"], user["password"])
    client = browser()
    kcadm.run("update", f"users/{user['id']}", "-r", REALM, "-s",
              'requiredActions=["webauthn-register-passwordless"]')
    page = app_login(client, user["name"], user["password"])
    action = page.form("register")
    assert action, f"no passkey registration form: {page.status} {page.url.split('?')[0]}"
    grant(kcadm, user, "moderator")
    passkey = Passkey(str(client.base_url).rstrip("/"))
    go(client, action, passkey.registration(page.text))
    assert passkeys_of(kcadm, user) == []
    assert_no_session(client, accounts, user)


def test_a_privileged_account_can_add_a_second_passkey(browser, accounts, kcadm):
    user, passkey = privileged(kcadm, browser, accounts, "moderator", with_passkey=True)
    client = browser()
    passkey_login(client, passkey)
    page = action_page(client, "webauthn-register-passwordless")
    if page.form("webauth"):
        page, _, _ = passkey_login(client, passkey, page=page)
    second = Passkey(str(client.base_url).rstrip("/"))
    go(client, page.form("register"), second.registration(page.text, label="second passkey"))
    assert len(passkeys_of(kcadm, user)) == 2


def test_a_role_added_to_a_group_ends_the_members_sessions(browser, accounts, kcadm):
    user = accounts.create("member")
    name = new_name("grp")
    kcadm.run("create", "groups", "-r", REALM, "-s", f"name={name}")
    group = kcadm.json("get", "groups", "-r", REALM, "-q", f"search={name}")[0]["id"]
    try:
        kcadm.run("update", f"users/{user['id']}/groups/{group}", "-r", REALM, "-n")
        signed_in(browser(), user["name"], user["password"])
        assert accounts.sessions(user["id"])
        kcadm.run("add-roles", "-r", REALM, "--gid", group, "--rolename", "moderator")
        assert accounts.sessions(user["id"]) == []
    finally:
        kcadm.run("delete", f"groups/{group}", "-r", REALM, check=False)
