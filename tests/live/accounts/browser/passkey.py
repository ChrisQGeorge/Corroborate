"""Enrols a passkey in Chromium with a CDP virtual authenticator, then signs in with it. Prints one JSON object.

Input (environment): EDGE_URL, EDGE_HOST, EDGE_IP, ACCOUNT, PASSWORD. The instance CA is mounted at /ca.crt.
"""
import base64
import hashlib
import json
import os
import secrets
import subprocess
from pathlib import Path
from urllib.parse import urlencode

from playwright.sync_api import sync_playwright

URL = os.environ["EDGE_URL"]
REALM = f"{URL}/auth/realms/corroborate"


def trust_ca() -> None:
    db = Path.home() / ".pki" / "nssdb"
    db.mkdir(parents=True, exist_ok=True)
    subprocess.run(["certutil", "-d", f"sql:{db}", "-N", "--empty-password"], check=True)
    subprocess.run(["certutil", "-d", f"sql:{db}", "-A", "-t", "C,,", "-n", "instance", "-i", "/ca.crt"], check=True)


def signed_in(page) -> int:
    page.goto(f"{URL}/")
    return page.evaluate("async () => (await fetch('/api/me')).status")


def sign_out_locally(context) -> None:
    context.clear_cookies()


def enrol_url() -> str:
    challenge = base64.urlsafe_b64encode(hashlib.sha256(secrets.token_bytes(32)).digest()).decode().rstrip("=")
    return f"{REALM}/protocol/openid-connect/auth?" + urlencode({
        "client_id": "account-console", "redirect_uri": f"{REALM}/account/", "response_type": "code",
        "scope": "openid", "code_challenge": challenge, "code_challenge_method": "S256",
        "kc_action": "webauthn-register-passwordless"})


def passkey_attempt(context, page) -> int:
    """The login page asks the authenticator by itself (conditional UI); if it has not signed in, press the button."""
    sign_out_locally(context)
    page.goto(f"{URL}/oauth2/start?rd=/")
    page.wait_for_timeout(5000)
    button = page.locator("#authenticateWebAuthnButton")
    if "/auth/realms/" in page.url and button.is_visible():
        button.click()
        page.wait_for_timeout(5000)
    return signed_in(page)


def main() -> None:
    trust_ca()
    result = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chromium", args=[
            f"--host-resolver-rules=MAP {os.environ['EDGE_HOST']} {os.environ['EDGE_IP']}"])
        context = browser.new_context()  # certificate errors are not ignored
        page = context.new_page()
        page.on("dialog", lambda d: d.accept("test passkey"))
        cdp = context.new_cdp_session(page)
        cdp.send("WebAuthn.enable")
        authenticator = cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
            "protocol": "ctap2", "transport": "internal", "hasResidentKey": True, "hasUserVerification": True,
            "isUserVerified": True, "automaticPresenceSimulation": True}})["authenticatorId"]

        page.goto(f"{URL}/oauth2/start?rd=/")
        page.fill("#username", os.environ["ACCOUNT"])
        page.fill("#password", os.environ["PASSWORD"])
        page.click("#kc-login")
        page.wait_for_load_state()
        result["password_login"] = signed_in(page)

        page.goto(enrol_url())
        page.locator("#registerWebAuthn").click()
        page.wait_for_url(f"{REALM}/account/**")
        result["credentials"] = len(cdp.send("WebAuthn.getCredentials", {"authenticatorId": authenticator})["credentials"])

        sign_out_locally(context)
        result["signed_out"] = signed_in(page)
        result["passkey_login"] = passkey_attempt(context, page)

        cdp.send("WebAuthn.setUserVerified", {"authenticatorId": authenticator, "isUserVerified": False})
        result["unverified_login"] = passkey_attempt(context, page)
        browser.close()
    print("RESULT " + json.dumps(result))


if __name__ == "__main__":
    main()
