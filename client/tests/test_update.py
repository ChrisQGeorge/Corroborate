"""Finding a release or an alpha on GitHub, with no network."""

import io
import json
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from corroborate import update

COMMIT = "ab" * 20
OURS = "cd" * 20
OWN = update.Running("0.1.0", OURS, alpha=False)


def release(tag, prerelease=False, draft=False, body="Notes"):
    return {"tag_name": tag, "prerelease": prerelease, "draft": draft, "body": body}


def commit(sha, message="x"):
    committer = {"date": "2026-01-02T03:04:05Z"}
    return {"sha": sha, "commit": {"message": message, "committer": committer}}


def archive(*names) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as zipped:
        for name in names:
            zipped.writestr(name, "x")
    return data.getvalue()


@pytest.fixture
def github(monkeypatch):
    """A stand-in: set .releases, .commits, .status, .headers or .zip; .asked lists paths."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            server.asked.append(self.path)
            status = server.status
            if "/zip/" in self.path:
                body = server.zip
            elif "/commits?" in self.path:
                status = status if server.commits else 404
                body = json.dumps(server.commits).encode()
            elif "/commits/" in self.path:
                body = json.dumps({"sha": COMMIT}).encode()
            else:
                body = json.dumps(server.releases).encode()
            self.send_response(status)
            for name, value in {"Content-Length": len(body), **server.headers}.items():
                self.send_header(name, str(value))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.releases, server.commits, server.asked = [], [], []
    server.status, server.headers = 200, {}
    server.zip = archive("Corroborate-x/client/uv.lock")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("CORROBORATE_TEST_GITHUB", f"127.0.0.1:{server.server_port}")
    yield server
    server.shutdown()
    server.server_close()


def test_the_highest_full_release_is_offered(github):
    github.releases = [
        release("v0.10.0"),
        release("v0.9.0"),
        release("v0.11.0", prerelease=True),
        release("v9.0.0", draft=True),
        release("v5.0.0; rm -rf ~"),
        release("v５.0.0"),
        release("v6.0.0/../x"),
    ]
    offer = update.check(OWN, alpha=False)
    assert (offer.version, offer.commit) == ("0.10.0", COMMIT)
    assert github.asked[-1].endswith("/commits/refs/tags/v0.10.0")


@pytest.mark.parametrize(
    "releases, message",
    [
        ([], "No release"),
        ([release("v0.2.0", prerelease=True)], "No release"),
        ([release("v0.2.0")], "already have"),
        ([release("v0.1.0")], "older than this copy"),
        ({"message": "?"}, "unexpected"),
    ],
)
def test_nothing_to_offer_says_why(github, releases, message):
    github.releases = releases
    with pytest.raises(update.Failed, match=message):
        update.check(update.Running("0.2.0", OURS, False), alpha=False)


@pytest.mark.parametrize("version", ["0.2.0", "0.1.0"])
def test_leaving_alpha_offers_an_equal_or_older_release(github, version):
    alpha = update.Running("0.2.0", OURS, alpha=True)
    github.releases = [release(f"v{version}")]
    assert update.check(alpha, alpha=False).version == version
    github.releases = []
    with pytest.raises(update.Failed, match="Your alpha stays installed"):
        update.check(alpha, alpha=False)


@pytest.mark.parametrize(
    "history, titles",
    [
        ([COMMIT, "1" * 40, OURS, "2" * 40], 2),  # everything since ours
        ([COMMIT, *("123456789"[i] * 40 for i in range(9))], 5),  # ours is not there
    ],
)
def test_the_alpha_is_the_branch_head_with_what_is_new(github, history, titles):
    github.commits = [commit(sha, "<b>title</b>\n\nbody") for sha in history]
    offer = update.check(OWN, alpha=True)
    assert (offer.version, offer.commit, offer.date) == (None, COMMIT, "2026-01-02")
    assert offer.notes.splitlines() == ["- <b>title</b>"] * titles
    assert update.ALPHA_BRANCH in github.asked[0]


def test_half_characters_from_github_are_replaced(github):
    github.releases = [release("v0.2.0", body="x\ud800y")]
    assert update.check(OWN, alpha=False).notes == "x?y"
    github.commits = [commit(COMMIT, "x\udfffy")]
    assert update.check(OWN, alpha=True).notes == "- x?y"


def test_no_alpha_to_offer_says_why(github):
    with pytest.raises(update.Failed, match="no alpha version"):
        update.check(OWN, alpha=True)
    github.commits = [commit(OURS)]
    with pytest.raises(update.Failed, match="already have the newest alpha"):
        update.check(OWN, alpha=True)
    github.commits = [commit("../x")]
    with pytest.raises(update.Failed, match="unexpected"):
        update.check(OWN, alpha=True)


def test_rate_limit_redirect_and_offline(github, monkeypatch):
    github.status, github.headers = 403, {"X-RateLimit-Reset": "1800000000"}
    with pytest.raises(update.Failed, match="limiting requests.*after [0-9]"):
        update.check(OWN, False)
    github.status, github.headers = 302, {"Location": "http://example.invalid/"}
    with pytest.raises(update.Failed, match="status 302"):
        update.check(OWN, False)
    monkeypatch.setenv("CORROBORATE_TEST_GITHUB", "127.0.0.1:1")
    with pytest.raises(update.Failed, match="Could not reach"):
        update.check(OWN, False)


@pytest.mark.parametrize("value", ["example.com:80", "127.0.0.1:80@example.com", "localhost:80"])
def test_the_test_address_must_be_this_computer(monkeypatch, value):
    monkeypatch.setenv("CORROBORATE_TEST_GITHUB", value)
    assert update.connect(update.API_HOST).host == update.API_HOST


def test_current_json_cannot_point_elsewhere(tmp_path):
    bad = {"current": {"version": "9.0.0", "folder": "../../evil"}}
    (tmp_path / "current.json").write_text(json.dumps(bad), encoding="utf-8")
    assert update.read_current(tmp_path)["current"] is None


def test_an_updated_environment_belongs_to_one_launcher(tmp_path):
    entry = {"version": "0.0.1", "folder": "0.0.1-" + "a" * 12}
    python = update.python_in(tmp_path / entry["folder"])
    python.parent.mkdir(parents=True)
    python.touch()
    update.write_current(tmp_path, entry, None, "0.2.0 abc")
    assert update.chosen(tmp_path, "0.2.0 abc") == entry  # older than the launcher, still run
    assert update.chosen(tmp_path, "0.2.0 def") is None  # reinstalled by command
