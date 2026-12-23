"""Form responses for login and password reset."""
import time

import pytest

from flows import email_of, go, new_name, new_password, wait_mail
from pages import cookie_names, headers_of, login_response, normalise, reset_form, visible_error


def assert_same(one, one_id, other, other_id):
    assert one.status_code == other.status_code
    assert headers_of(one) == headers_of(other)
    assert cookie_names(one) == cookie_names(other)
    assert visible_error(one.text) == visible_error(other.text)
    assert normalise(one.text, one_id) == normalise(other.text, other_id)


@pytest.mark.parametrize("form", ["username", "email"])
def test_login_unknown_and_wrong_password_identical(browser, accounts, form):
    user = accounts.create()
    missing = new_name()
    known, unknown = user["name"], missing
    if form == "email":
        known, unknown = user["email"], email_of(missing)
    client = browser()
    one = login_response(client, known, "wrong-" + new_password())
    other = login_response(client, unknown, "wrong-" + new_password())
    assert_same(one, known, other, unknown)
    assert "Invalid username" in visible_error(one.text), "the error text was not found on the page"


@pytest.mark.parametrize("form", ["username", "email"])
def test_reset_request_responses_identical(browser, accounts, mailpit, form):
    user = accounts.create()
    missing = new_name()
    known, unknown = user["name"], missing
    if form == "email":
        known, unknown = user["email"], email_of(missing)
    mailpit.clear()
    client, seen = browser(), []
    for identifier in (known, unknown):
        response = client.post(reset_form(client), data={"username": identifier})
        location = response.headers.get("location")
        page = go(client, location) if location else None
        seen.append((response, page))
    (one, one_page), (other, other_page) = seen
    assert one.status_code == other.status_code
    assert cookie_names(one) == cookie_names(other)
    if one_page:
        assert other_page, "only one of the two requests redirected"
        assert one_page.status == other_page.status
        assert normalise(one_page.text, known) == normalise(other_page.text, unknown)
    else:
        assert_same(one, known, other, unknown)
    wait_mail(mailpit, user["email"])
    time.sleep(3)
    sent = [to["Address"] for m in mailpit.messages() if not m["From"]["Address"].startswith("alerts") for to in m["To"]]
    assert sent == [user["email"]], "a mail was sent for the unknown identifier"
