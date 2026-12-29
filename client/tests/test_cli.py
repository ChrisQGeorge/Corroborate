import http.client
import re
import socket
import subprocess
import sys

import pytest

from corroborate import cli


@pytest.fixture
def served(monkeypatch, tmp_path):
    """Run main() without serving: record the socket and app it would have served."""
    served = {}

    def run(server, sockets):
        served["address"] = sockets[0].getsockname()
        served["state"] = server.config.app.state
        sockets[0].close()

    monkeypatch.setattr(cli.uvicorn.Server, "run", run)
    monkeypatch.setattr(cli.Path, "home", lambda: tmp_path)
    return served


def test_first_start_creates_the_collection(served, tmp_path, capsys):
    assert cli.main(["--no-browser"]) == 0
    assert (tmp_path / "corroborate-collection" / "collection.toml").is_file()
    host, port = served["address"]
    assert host == "127.0.0.1"
    assert served["state"].port == port
    assert f"http://127.0.0.1:{port}/" in capsys.readouterr().out


def test_second_start_keeps_the_collection(served, tmp_path):
    cli.main(["--no-browser", "--collection", str(tmp_path / "mine")])
    info = tmp_path / "mine" / "collection.toml"
    info.write_text('format = 1\ntitle = "Kept"\n', encoding="utf-8")
    assert cli.main(["--no-browser", "--collection", str(tmp_path / "mine")]) == 0
    assert "Kept" in info.read_text(encoding="utf-8")


def test_sample(served, tmp_path):
    assert cli.main(["--no-browser", "--sample"]) == 0
    folder = tmp_path / "corroborate-sample"
    assert list(folder.glob("inquiries/*.toml"))
    assert cli.main(["--no-browser", "--sample"]) == 0  # opening it again is fine


def test_sample_never_writes_into_other_files(served, tmp_path, capsys):
    (tmp_path / "notes.txt").write_text("mine", encoding="utf-8")
    assert cli.main(["--no-browser", "--sample", "--collection", str(tmp_path)]) == 1
    assert [p.name for p in tmp_path.iterdir()] == ["notes.txt"]
    assert "corroborate:" in capsys.readouterr().err


def test_busy_ports(served, monkeypatch, capsys):
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        # Asked for by number: say so and stop.
        assert cli.main(["--no-browser", "--port", str(port)]) == 1
        assert capsys.readouterr().err
        assert "address" not in served
        # Only the default: take another one.
        monkeypatch.setattr(cli, "DEFAULT_PORT", port)
        assert cli.main(["--no-browser"]) == 0
        assert served["address"][1] != port


@pytest.mark.parametrize("port", ["0", "80", "70000", "x"])
def test_bad_port_number(served, port):
    with pytest.raises(SystemExit):
        cli.main(["--no-browser", "--port", port])


def test_browser_opens_at_the_printed_address(served, monkeypatch):
    opened = []

    class Now:
        def __init__(self, delay, function, args):
            self.start = lambda: function(*args)

    monkeypatch.setattr(cli.threading, "Timer", Now)
    monkeypatch.setattr(cli.webbrowser, "open", opened.append)
    cli.main([])
    assert opened == [f"http://127.0.0.1:{served['address'][1]}/"]


# Runs the real command in its own process, where an audit hook sees every attempt
# to look up a name or reach an address, from this code or any dependency.
GUARD = """
import sys

def guard(event, args):
    if event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        address = args[1]
    elif event in ("socket.getaddrinfo", "socket.gethostbyname"):
        address = (args[0],)
    else:
        return
    if not (isinstance(address, tuple) and address[0] in ("127.0.0.1", "::1", None)):
        print("OUTBOUND", event, address, file=sys.stderr, flush=True)
        raise RuntimeError("outbound network request")

sys.addaudithook(guard)
"""


def test_the_guard_catches_an_outbound_request():
    script = GUARD + "import socket\nsocket.getaddrinfo('example.invalid', 80)\n"
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert "OUTBOUND socket.getaddrinfo" in result.stderr


def test_the_running_app_makes_no_outbound_requests(tmp_path, monkeypatch):
    # The settings that switch on FastAPI's own telemetry export.
    monkeypatch.setenv("FASTAPI_OTEL_AUTO_CONFIGURE", "true")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://telemetry.example.invalid")
    # Even with getting DOJ hashes turned on, starting and reading contact nobody. The sample
    # has cited DOJ documents with no hash.
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path))
    (tmp_path / cli.SETTINGS).write_text("doj_fetch = true\n", encoding="utf-8")
    script = GUARD + "from corroborate.cli import main\nraise SystemExit(main(sys.argv[1:]))\n"
    command = [sys.executable, "-c", script, "--no-browser", "--sample"]
    server = subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8"
    )
    try:
        server.stdout.readline()  # "Collection: ..."
        port = int(re.search(r"127\.0\.0\.1:(\d+)", server.stdout.readline())[1])
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
        for path in ("/", "/documents", "/static/style.css"):
            connection.request("GET", path)
            response = connection.getresponse()
            response.read()
            assert response.status == 200
    finally:
        server.terminate()
        _, errors = server.communicate(timeout=20)
    assert "OUTBOUND" not in errors and "Traceback" not in errors, errors
