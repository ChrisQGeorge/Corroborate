"""Helpers for comparing the pages Keycloak returns for different identifiers."""
import re
from html import unescape

from flows import app_login_page, go

VOLATILE_HEADERS = {"date", "set-cookie", "content-length", "x-request-id", "traceparent"}


def login_response(client, identifier: str, password: str):
    """A fresh login page, then the credential POST. Returns the raw response of the POST."""
    client.cookies.clear()
    action = app_login_page(client).form("kc-form-login")
    assert action, "no login form"
    return client.post(action, data={"username": identifier, "password": password, "credentialId": ""})


def reset_form(client) -> str:
    client.cookies.clear()
    login = app_login_page(client)
    page = go(client, login.link(r"login-actions/reset-credentials"))
    action = page.form("kc-reset-password-form") or page.form("kc-form-login")  # the second only in a changed flow
    assert action, "no reset form"
    return action


def normalise(body: str, *identifiers: str) -> str:
    """Removes what differs between two sessions: flow ids, tokens and the echoed identifier."""
    body = unescape(body)
    for identifier in identifiers:
        body = body.replace(identifier, "IDENTIFIER")
    body = re.sub(r"(session_code|execution|tab_id|client_data|auth_session_id|key)=[^&\"'\\ ]+", r"\1=X", body)
    body = re.sub(r"(?i)\b(nonce|integrity)=\"[^\"]*\"", r'\1="X"', body)
    body = re.sub(r"(checkAuthSession|startSessionPolling|checkCookiesAndSetTimer)\((.|\n)*?\);", r"\1(X);", body)
    body = re.sub(r"\"[A-Za-z0-9_-]{30,}(\.[A-Za-z0-9_-]+)*\"", '"X"', body)
    body = re.sub(r"\b(challenge)(\s*:\s*)\"[^\"]*\"", r'\1\2"X"', body)
    return body


def headers_of(response) -> list:
    return sorted((k.lower(), "X" if k.lower() in VOLATILE_HEADERS else v) for k, v in response.headers.multi_items())


def cookie_names(response) -> list:
    return sorted(h.split("=", 1)[0] for h in response.headers.get_list("set-cookie"))


def visible_error(body: str) -> str:
    found = re.findall(r'(?s)(?:id="input-error[^"]*"|class="[^"]*(?:alert-title|alert__title|kc-feedback-text)[^"]*")[^>]*>(.*?)</', body)
    return " ".join(re.sub(r"<[^>]+>", "", f).strip() for f in found)
