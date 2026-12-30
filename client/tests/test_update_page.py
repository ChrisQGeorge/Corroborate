"""The Update page."""

import pytest
from fastapi.testclient import TestClient

from corroborate import installer, launch, update
from corroborate.web.app import create_app

PORT = 8765
OWN = f"http://127.0.0.1:{PORT}"


@pytest.fixture
def app(tmp_path):
    return create_app(tmp_path / "collection", PORT)


@pytest.fixture
def client(app):
    return TestClient(app, base_url=OWN, headers={"origin": OWN})


@pytest.fixture
def installed(monkeypatch, tmp_path):
    variables = {launch.APP: tmp_path, launch.UV: "uv", launch.LAUNCHER: "0.1.0 "}
    for name, value in variables.items():
        monkeypatch.setenv(name, str(value))


def test_a_copy_that_cannot_update_says_so(client, app):
    assert "cannot update itself" in client.get("/update").text
    for path in ("/update/check", "/update/install"):
        assert client.post(path, data={"token": app.state.token}).status_code == 400


def test_opening_the_page_contacts_nobody(client, installed, monkeypatch):
    monkeypatch.setattr(update, "connect", lambda host: pytest.fail("contacted GitHub"))
    assert "Check for updates" in client.get("/update").text


def test_the_copy_is_still_named_after_an_alpha_did_not_start(client, installed, tmp_path):
    update.write_current(tmp_path, None, None, "0.1.0 ", "alpha abc", "/home/me/kept-copy")
    assert "/home/me/kept-copy" in client.get("/update").text


@pytest.mark.parametrize("alpha", [False, True])
def test_check_then_install_what_was_shown(client, app, installed, monkeypatch, alpha):
    offered = update.Offer("c" * 40, None if alpha else "9.0.0", "<script>alert(1)</script>")
    monkeypatch.setattr(update, "check", lambda running, wanted: offered)
    done, stopped = [], []

    def install(folder, uv, offer, launcher, collection):
        done.append((offer, collection))

    monkeypatch.setattr(installer, "install", install)
    app.state.stop = lambda: stopped.append(True)
    token = {"token": app.state.token}
    assert "Check for updates first" in client.post("/update/install", data=token).text
    checked = {**token, "alpha": "yes"} if alpha else token
    text = client.post("/update/check", data=checked).text
    assert "&lt;script&gt;" in text and "<script>" not in text
    text = client.post("/update/install", data={**token, "commit": "d" * 40}).text
    assert 'http-equiv="refresh"' in text
    assert (done, stopped, app.state.restart) == ([(offered, app.state.root)], [True], True)


def test_the_box_is_remembered_and_ticking_contacts_nobody(app, installed, monkeypatch):
    monkeypatch.setattr(update, "connect", lambda host: pytest.fail("contacted GitHub"))
    monkeypatch.setattr(update, "check", lambda running, wanted: update.Offer("c" * 40, None, ""))
    token = {"token": app.state.token}
    box = 'name="alpha" value="yes" checked'
    with TestClient(app, base_url=OWN, headers={"origin": OWN}) as client:
        assert box not in client.get("/update").text
        client.post("/update/check", data={**token, "alpha": "yes"})
    later = create_app(app.state.root, PORT)  # as after a restart
    assert box in TestClient(later, base_url=OWN).get("/update").text


@pytest.mark.parametrize("path", ["/update/check", "/update/install"])
def test_both_buttons_refuse_other_pages(client, app, installed, path):
    assert client.post(path, data={"token": "wrong"}).status_code == 403
    elsewhere = {"origin": "https://example.com"}
    data = {"token": app.state.token}
    assert client.post(path, data=data, headers=elsewhere).status_code == 403
