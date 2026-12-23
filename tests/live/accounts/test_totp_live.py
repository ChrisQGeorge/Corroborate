"""One-time codes: enrolment, login, and single use of a code."""
import re
import time

from flows import REALM, action_page, app_login, go, me, signed_in
from ops_login import totp


def hidden(page, name: str) -> str:
    found = re.search(rf'name="{name}"[^>]*value="([^"]+)"', page.text) or re.search(
        rf'value="([^"]+)"[^>]*name="{name}"', page.text)
    assert found, f"no {name} on {page.url.split('?')[0]}"
    return found.group(1)


def next_window() -> None:
    time.sleep(30 - time.time() % 30 + 0.5)


def code_login(browser, user, code):
    client = browser()
    page = app_login(client, user["name"], user["password"])
    action = page.form("kc-otp-login-form")
    assert action, "the second factor was not asked for"
    assert me(client) == 401, "a session exists before the code was given"
    go(client, action, {"otp": code})
    return me(client)


def test_totp_enrol_and_login(browser, accounts, kcadm):
    user = accounts.create("otp")
    client = signed_in(browser(), user["name"], user["password"])
    page = action_page(client, "CONFIGURE_TOTP")
    page = go(client, page.link(r"mode=manual")) if page.link(r"mode=manual") else page
    secret = hidden(page, "totpSecret")
    go(client, page.form("kc-totp-settings-form"), {"totp": totp(secret), "totpSecret": secret, "userLabel": "t"})
    types = [c["type"] for c in kcadm.json("get", f"users/{user['id']}/credentials", "-r", REALM)]
    assert "otp" in types, types
    next_window()
    code = totp(secret)
    wrong = f"{(int(code) + 500000) % 10**6:06d}"
    assert code_login(browser, user, wrong) == 401
    time.sleep(1.2)
    assert code_login(browser, user, code) == 200
    assert code_login(browser, user, code) == 401, "a code was accepted twice"
