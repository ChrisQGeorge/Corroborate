"""Remember Me lifetimes and "sign out all devices". The application holds no session code: Keycloak's sessions are
revoked and oauth2-proxy drops its own session at the next refresh. The instance must use the short refresh interval:

    tests/stack/stack.sh up --file tests/stack/relaxed-limits.yml --file tests/stack/short-refresh.yml
"""
import re
import time
from email.utils import parsedate_to_datetime

import pytest

from flows import REALM, account_api, account_tokens, app_login, me, signed_in
from realm_fixtures import accounts, browser, realm_setting  # noqa: F401

REFRESH = 5
DAY = 24 * 3600


def valkey_sessions(stack) -> set:
    out = stack.exec("valkey", "sh", "-c",
                     'REDISCLI_AUTH="$(cat /run/secrets/valkey_password)" valkey-cli --scan --pattern "__Host-*"')
    return set(out.stdout.split())


def lifetime(header: str) -> float:
    """Seconds of life in one Set-Cookie header, 0 for a browser-session cookie."""
    found = re.search(r"(?i)max-age=(\d+)", header)
    if found:
        return int(found.group(1))
    found = re.search(r"(?i)expires=([^;]+)", header)
    return parsedate_to_datetime(found.group(1)).timestamp() - time.time() if found else 0


def set_cookies(client) -> dict:
    """Records the Set-Cookie headers this client receives, by cookie name."""
    seen = {}

    def record(response):
        for header in response.headers.get_list("set-cookie"):
            name, _, value = header.partition("=")
            if value.split(";")[0].strip('"'):
                seen[name] = header

    client.event_hooks["response"].append(record)
    return seen


@pytest.fixture(scope="module", autouse=True)
def short_refresh(stack):
    out = stack.compose("config", "--format", "json").stdout
    assert '"OAUTH2_PROXY_COOKIE_REFRESH": "5s"' in out, "start the instance with tests/stack/short-refresh.yml"


@pytest.mark.parametrize("remember,idle,maximum", [(True, 30 * DAY, 90 * DAY), (False, 1800, 36000)])
def test_session_lifetimes(browser, accounts, remember, idle, maximum):
    user = accounts.create()
    client = browser()
    cookies = set_cookies(client)
    signed_in(client, user["name"], user["password"], remember=remember)
    assert abs(lifetime(cookies["__Host-corroborate"]) - 90 * DAY) < 600, "proxy cookie"
    assert abs(lifetime(cookies["KEYCLOAK_SESSION"]) - maximum) < 600, cookies["KEYCLOAK_SESSION"].split(";", 1)[1]
    assert bool(lifetime(cookies["KEYCLOAK_IDENTITY"])) is remember
    assert accounts.sessions(user["id"])[0]["rememberMe"] is remember
    assert abs(account_tokens(client)["refresh_expires_in"] - idle) < 130


def test_an_unremembered_session_ends_with_its_realm_lifetime(browser, accounts, realm_setting):
    """The proxy cookie lives 90 days; the refresh is what enforces the shorter realm limits."""
    user = accounts.create()
    realm_setting(ssoSessionIdleTimeout=15, ssoSessionMaxLifespan=15)
    plain = signed_in(browser(), user["name"], user["password"])
    remembered = signed_in(browser(), user["name"], user["password"], remember=True)
    time.sleep(15 + REFRESH + 2)
    assert me(plain) == 401
    assert me(remembered) == 200


def sign_out_everywhere(client):
    """What the account console's "sign out all devices" does: end the other sessions, then log out."""
    tokens = account_tokens(client)
    response = account_api(client, tokens["access_token"], "DELETE", "/sessions")
    assert response.status_code == 204, (response.status_code, response.text[:200])
    client.post(f"/auth/realms/{REALM}/protocol/openid-connect/logout",
                data={"client_id": "account-console", "refresh_token": tokens["refresh_token"]})


def test_sign_out_all_devices_ends_every_application_session(stack, browser, accounts):
    user = accounts.create()
    before = valkey_sessions(stack)
    first = signed_in(browser(), user["name"], user["password"])
    second = signed_in(browser(), user["name"], user["password"], remember=True)
    mine = valkey_sessions(stack) - before
    assert len(mine) == 2
    sign_out_everywhere(first)
    assert accounts.sessions(user["id"]) == []
    time.sleep(REFRESH + 2)
    assert [me(first), me(second)] == [401, 401]
    assert not mine & valkey_sessions(stack), "the proxy kept a session"


def test_account_console_is_served_on_the_public_edge(browser):
    response = browser().get(f"/auth/realms/{REALM}/account/account-security/device-activity")
    assert response.status_code == 200 and "account" in response.text.lower()
