"""The launcher, with small scripts standing in for the app."""

import json
import sys

import pytest

from corroborate import launch, update

FOLDER = "99.0.0-" + "a" * 12


@pytest.fixture
def versions(tmp_path, monkeypatch):
    """Run `versions(old, new)`: two scripts, the second used once current.json names it."""

    def use(old: str, new: str):
        for name, code in (("old.py", old), ("new.py", new)):
            (tmp_path / name).write_text("import json, os, sys\n" + code, encoding="utf-8")
        python = update.python_in(tmp_path / FOLDER)
        python.parent.mkdir(parents=True)
        python.touch()

        def command(chosen):
            script = "old.py" if chosen == sys.executable else "new.py"
            return [sys.executable, str(tmp_path / script)]

        monkeypatch.setattr(launch, "_command", command)
        return launch._launch(tmp_path, "uv", ["--sample"], restartable=True)

    return use


def switch(tmp_path) -> str:
    """Script lines that install "the new version" and ask to be restarted."""
    entry = {"version": "99.0.0", "folder": FOLDER}
    entry["backup"] = "kept-copy"
    data = json.dumps({"current": entry, "launcher": launch.identity()})
    return (
        f"open({str(tmp_path / 'current.json')!r}, 'w').write({data!r})\n"
        "open(os.environ['CORROBORATE_HANDOFF'], 'w').write('{\"port\": 45678}')\n"
        "sys.exit(75)\n"
    )


def record(tmp_path) -> str:
    return f"open({str(tmp_path / 'arguments')!r}, 'w').write(json.dumps(sys.argv[1:]))\n"


def test_restart_runs_the_new_version_on_the_same_port(tmp_path, versions):
    assert versions(switch(tmp_path), record(tmp_path)) == 0
    arguments = json.loads((tmp_path / "arguments").read_text())
    assert arguments == ["--sample", "--port", "45678", "--no-browser"]
    assert not list(tmp_path.glob("handoff-*"))


def test_a_new_version_that_fails_to_start_is_dropped(tmp_path, versions, capsys):
    old = f"if '--port' in sys.argv:\n    {record(tmp_path)}    sys.exit(0)\n" + switch(tmp_path)
    assert versions(old, "sys.exit(1)\n") == 0
    state = update.read_current(tmp_path)
    assert (state["current"], state["failed"]) == (None, "99.0.0")
    assert state["failed_backup"] == "kept-copy"
    assert "did not start" in capsys.readouterr().err
    assert (tmp_path / "arguments").exists()


def test_only_installed_copies_start_a_child(monkeypatch, tmp_path):
    assert launch.run([], restartable=True) is None  # no uv receipt
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    (tmp_path / "uv-receipt.toml").touch()
    monkeypatch.setenv(launch.CHILD, "1")
    assert launch.run([], restartable=True) is None
