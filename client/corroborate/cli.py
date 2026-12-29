"""The `corroborate` command: open a collection folder and serve it on this computer only."""

import argparse
import contextlib
import errno
import socket
import sys
import threading
import webbrowser
from pathlib import Path

import uvicorn

from corroborate import launch, public_cli, store
from corroborate.model import printable
from corroborate.web.app import create_app

DEFAULT_PORT = 8765
SETTINGS = ".corroborate-settings.toml"  # in the home folder, outside any collection


def _listen(port: int | None) -> socket.socket:
    """A socket on 127.0.0.1. Without --port, any free port will do if the default is taken."""
    sock = socket.socket()
    # Allows an immediate restart. On Windows this option would let two programs share a port.
    if sys.platform != "win32":
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("127.0.0.1", port or DEFAULT_PORT))
    except OSError:
        if port:
            sock.close()
            raise
        sock.bind(("127.0.0.1", 0))
    sock.listen()
    return sock


def _open_collection(folder: Path | None, sample: bool) -> Path:
    """Create the collection if there is none. An existing one is opened as it is."""
    name = "corroborate-sample" if sample else "corroborate-collection"
    root = (folder or Path.home() / name).expanduser()
    if not sample:
        store.init_collection(root)
    elif not (root / "collection.toml").exists():
        store.copy_sample(root)
    store.load_collection(root)  # stop here, not in the browser, if collection.toml is unreadable
    return root


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    # An installed copy runs the newest installed version in a child process.
    code = launch.run(argv, restartable=not argv or argv[0] not in public_cli.COMMANDS)
    if code is not None:
        return code
    if argv and argv[0] in public_cli.COMMANDS:
        return public_cli.main(argv)
    description = "Connect documents and record why."
    others = "Signing and websites: corroborate site | keygen | sign | check (add --help)."
    parser = argparse.ArgumentParser(prog="corroborate", description=description, epilog=others)
    help_text = "collection folder (default: in your home folder)"
    parser.add_argument("--collection", type=Path, help=help_text)
    parser.add_argument("--port", type=int, help=f"port on 127.0.0.1 (default: {DEFAULT_PORT})")
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser")
    parser.add_argument("--sample", action="store_true", help="open the example collection")
    args = parser.parse_args(argv)
    # Browsers leave ":80" out of the Host header, which the server would then refuse.
    if args.port is not None and not 1024 <= args.port <= 65535:
        parser.error("--port must be between 1024 and 65535")

    try:
        root = _open_collection(args.collection, args.sample)
        sock = _listen(args.port)
    except (store.StoreError, OSError) as error:
        if isinstance(error, OSError) and error.errno == errno.EADDRINUSE:
            error = f"port {args.port} is already in use. Leave --port out to take a free one."
        print(f"corroborate: {printable(str(error))}", file=sys.stderr)
        return 1

    # A Windows pipe or log file may not hold every character of a folder name.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}/"
    print(f"Collection: {root}\nOpen {url} (Ctrl+C to stop)", flush=True)
    if not args.no_browser:
        threading.Timer(0.5, webbrowser.open, [url]).start()

    app = create_app(root, port, Path.home() / SETTINGS)
    config = uvicorn.Config(app, access_log=False, log_level="warning", ws="none")
    server = uvicorn.Server(config)
    # The update page stops the server so that the launcher can start the new version.
    app.state.restart = False
    # The example has nothing of the user's to copy.
    app.state.back_up = not (args.sample and args.collection is None)
    app.state.stop = lambda: setattr(server, "should_exit", True)
    with contextlib.suppress(KeyboardInterrupt):
        server.run(sockets=[sock])
    return launch.hand_off(port) if app.state.restart else 0
