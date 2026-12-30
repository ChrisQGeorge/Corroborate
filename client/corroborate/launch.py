"""The permanent launcher: the copy installed with `uv tool install`.

It runs the app as a child process, from the newest environment, and starts it again after
an update. It is never updated itself, so what it and the child tell each other (the
environment variables below, the handoff file and exit code 75) must stay compatible.
"""

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

from . import update

CHILD = "CORROBORATE_CHILD"  # set for the child, so that it does not start another
UV = "CORROBORATE_UV"
APP = "CORROBORATE_APP"
HANDOFF = "CORROBORATE_HANDOFF"
LAUNCHER = "CORROBORATE_LAUNCHER"  # which launcher this is, for current.json
RESTART = 75  # the child's exit code for "an update is ready"
TRIAL = 15  # seconds a new version has to keep running
PORT_WAIT = 30


def find_uv() -> str | None:
    found = shutil.which("uv")
    if found:
        return os.path.abspath(found)
    default = Path.home() / ".local" / "bin" / ("uv.exe" if sys.platform == "win32" else "uv")
    return str(default) if default.is_file() else None


def updater() -> tuple[Path, str, str] | None:
    """In the child: the app folder, uv and the launcher. None if this copy cannot update."""
    app, uv, launcher = os.environ.get(APP), os.environ.get(UV), os.environ.get(LAUNCHER)
    return (Path(app), uv, launcher) if app and uv and launcher else None


def hand_off(port: int) -> int:
    """In the child, before it exits to be restarted."""
    Path(os.environ[HANDOFF]).write_text(json.dumps({"port": port}), encoding="utf-8")
    return RESTART


def identity() -> str:
    """Changes when the launcher is reinstalled with another version or commit."""
    return f"{update.installed_version()} {update.own_commit()}"


def _choose(app: Path, launcher: str) -> tuple[str, dict | None]:
    """The python to run, and its current.json entry if it is an updated one."""
    current = update.chosen(app, launcher)
    if current:
        return str(update.python_in(app / current["folder"])), current
    return sys.executable, None


def _command(python: str) -> list[str]:
    return [python, "-P", "-m", "corroborate"]  # -P: import nothing from the current folder


def _wait(child: subprocess.Popen, seconds: float | None = None) -> tuple[int | None, bool]:
    """The child's exit code (None if still running) and whether Ctrl+C was pressed.

    Ctrl+C in a terminal reaches the child too, so the launcher only waits for it to stop.
    """
    interrupted, deadline = False, None if seconds is None else time.monotonic() + seconds
    while True:
        try:
            left = None if deadline is None else max(0, deadline - time.monotonic())
            return child.wait(left), interrupted
        except subprocess.TimeoutExpired:
            return None, interrupted
        except KeyboardInterrupt:
            interrupted = True


def _wait_for_port(port: int) -> None:
    deadline = time.monotonic() + PORT_WAIT
    while time.monotonic() < deadline:
        with socket.socket() as sock:
            if sys.platform != "win32":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", port))
                return
            except OSError:
                time.sleep(0.5)


def _launch(app: Path, uv: str, argv: list[str], restartable: bool) -> int:
    handoff = app / f"handoff-{os.getpid()}.json"
    launcher = identity()  # read once: a reinstall while running changes the files
    variables = {**os.environ, CHILD: "1", UV: uv, APP: str(app), HANDOFF: str(handoff)}
    variables[LAUNCHER] = launcher
    children: list[subprocess.Popen] = []
    stopped = False

    def stop(*_):  # stopping the launcher stops the app with it
        nonlocal stopped
        stopped = True
        if children:
            children[-1].terminate()

    before = None if sys.platform == "win32" else signal.signal(signal.SIGTERM, stop)
    arguments, on_trial = argv, False
    try:
        while True:
            python, entry = _choose(app, launcher)
            children.append(subprocess.Popen(_command(python) + arguments, env=variables))
            code, interrupted = _wait(children[-1], TRIAL if on_trial else None)
            if code is None:  # it has run long enough
                code, interrupted = _wait(children[-1])
            elif on_trial and entry and code not in (0, RESTART) and not (interrupted or stopped):
                previous = update.read_current(app)["previous"]
                name = entry["version"]
                if entry["folder"].endswith("-alpha"):
                    name = f"alpha {entry['folder'].split('-')[1]}"
                backup = entry.get("backup")  # the page still has to say where it is
                update.write_current(app, previous, None, launcher, name, backup)
                print(
                    f"corroborate: version {name} did not start, "
                    "so the previous one is running again.",
                    file=sys.stderr,
                    flush=True,
                )
                on_trial = False
                continue
            if code != RESTART or interrupted or stopped or not restartable:
                return code
            try:
                port = int(json.loads(handoff.read_text(encoding="utf-8"))["port"])
            except (OSError, ValueError, KeyError, TypeError):
                return code
            # The same arguments, so the same collection, on the same address.
            arguments, on_trial = [*argv, "--port", str(port), "--no-browser"], True
            _wait_for_port(port)
    except KeyboardInterrupt:  # pressed between two children
        return 130
    finally:
        if before is not None:
            signal.signal(signal.SIGTERM, before)
        handoff.unlink(missing_ok=True)


def run(argv: list[str], restartable: bool) -> int | None:
    """Run the command in a child and return its exit code.

    None, meaning "carry on here", in the child itself and for every copy that was not
    installed with `uv tool install`.
    """
    if os.environ.get(CHILD) or not (Path(sys.prefix) / "uv-receipt.toml").exists():
        return None
    uv = find_uv()
    if uv is None:
        return None
    app = Path.home() / ".corroborate" / "app"
    try:
        # 0o700 as for the signing key, which is kept in the folder above.
        app.parent.mkdir(mode=0o700, exist_ok=True)
        app.mkdir(exist_ok=True)
    except OSError:
        return None
    return _launch(app, uv, argv, restartable)
