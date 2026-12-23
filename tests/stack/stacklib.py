"""Isolated copies of the development stack for live tests (stdlib only).

Each instance is the base file plus the dev overlay plus compose.test.yml, run under its own Compose project name
with free host ports, freshly generated secrets and an env file in a private temporary directory. The checkout's
.env and secrets/ are never read or written. The rendered configuration is checked before anything starts.
"""
import argparse
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
PREFIX = "cbtest-"
NAME_RE = re.compile(r"cbtest-[a-z0-9][a-z0-9-]{0,40}")
DEV_PORTS = {8443, 8025}
# Explicit per-network subnets: docker's default address pools hold only a few dozen networks. The range stays inside
# 172.16.0.0/12, which oauth2-proxy's trusted_proxy_ips covers.
SUBNET_POOL = ipaddress.ip_network("172.30.0.0/15")
SUBNET_PREFIX = 28
COMPOSE_FILES = [ROOT / "docker-compose.yml", ROOT / "docker-compose.dev.yml", HERE / "compose.test.yml"]


class StackError(RuntimeError):
    pass


def base_dir() -> Path:
    d = Path(os.environ.get("STACK_BASE") or f"/tmp/corroborate-stack-{os.getuid()}")
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    if d.stat().st_uid != os.getuid():
        raise StackError(f"{d} belongs to another user")
    return d


def check_name(name: str) -> str:
    """Only names with the test prefix are accepted, so the development project can never be addressed."""
    if not NAME_RE.fullmatch(name):
        raise StackError(f"refusing project name {name!r}: it must match {NAME_RE.pattern}")
    return name


def new_name(label: str = "") -> str:
    return check_name(PREFIX + (f"{label}-" if label else "") + secrets.token_hex(3))


def clean_env() -> dict:
    """The environment for docker. Shell variables outrank --env-file in Compose, so none are passed through."""
    keep = ("PATH", "HOME", "XDG_RUNTIME_DIR", "DOCKER_HOST", "DOCKER_CONFIG", "DOCKER_CONTEXT", "DOCKER_CERT_PATH")
    return {k: os.environ[k] for k in keep if k in os.environ}


def docker(*args: str, check: bool = True, **kw) -> subprocess.CompletedProcess:
    kw.setdefault("capture_output", True)
    kw.setdefault("text", True)
    p = subprocess.run(["docker", *args], env=clean_env(), **kw)
    if check and p.returncode:
        raise StackError(f"docker {' '.join(args[:6])}... failed ({p.returncode}): {(p.stderr or '')[-2000:]}")
    return p


def resources(name: str) -> dict:
    """Containers, volumes and networks carrying this Compose project label."""
    flt = f"label=com.docker.compose.project={check_name(name)}"
    return {kind: docker(*cmd, "--filter", flt, "-q").stdout.split()
            for kind, cmd in (("containers", ("ps", "-a")), ("volumes", ("volume", "ls")),
                              ("networks", ("network", "ls")))}


def free_ports(count: int) -> list:
    socks, ports = [], []
    try:
        while len(ports) < count:
            s = socket.socket()
            s.bind(("0.0.0.0", 0))
            socks.append(s)
            if s.getsockname()[1] not in DEV_PORTS:
                ports.append(s.getsockname()[1])
    finally:
        for s in socks:
            s.close()
    return ports


def used_subnets() -> list:
    """IPv4 ranges already taken by docker networks or host routes."""
    found = []
    ids = docker("network", "ls", "-q").stdout.split()
    if ids:  # a network removed between the two calls only drops out of the output
        for net in json.loads(docker("network", "inspect", *ids, check=False).stdout or "[]"):
            found += [c.get("Subnet") for c in (net.get("IPAM") or {}).get("Config") or []]
    try:
        routes = subprocess.run(["ip", "-4", "route"], capture_output=True, text=True).stdout
    except OSError:  # no iproute2: docker rejects an overlap and `up` retries
        routes = ""
    found += [w for line in routes.splitlines() for w in line.split()[:2] if w[:1].isdigit()]
    out = []
    for item in filter(None, found):
        net = ipaddress.ip_network(item, strict=False)
        if net.version == 4:
            out.append(net)
    return out


def free_subnets(count: int, used: list, start: int = None) -> list:
    """`count` unused blocks from the pool, searched from a random position so that parallel instances rarely meet."""
    size = 2 ** (32 - SUBNET_PREFIX)
    total = SUBNET_POOL.num_addresses // size
    start = secrets.randbelow(total) if start is None else start
    out = []
    for i in range(total):
        if len(out) == count:
            break
        address = SUBNET_POOL.network_address + ((start + i) % total) * size
        block = ipaddress.ip_network(f"{address}/{SUBNET_PREFIX}")
        if not any(block.overlaps(u) for u in used):
            out.append(str(block))
    if len(out) < count:
        raise StackError(f"no {count} free /{SUBNET_PREFIX} subnets left in {SUBNET_POOL}")
    return out


def read_env(path: Path) -> dict:
    out = {}
    for line in Path(path).read_text().splitlines():
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            out[k] = v
    return out


def write_env(path: Path, values: dict) -> None:
    path.write_text("".join(f"{k}={v}\n" for k, v in values.items()))
    path.chmod(0o600)


def secret_value(key: str) -> str:
    if key == "oauth2_proxy_cookie_secret":
        return secrets.token_hex(16)  # exactly 32 bytes, as scripts/init-secrets.sh produces
    if key == "smtp_password":
        return ""
    return secrets.token_urlsafe(32)


class Stack:
    """One instance, addressed through the env file that `up` wrote."""

    def __init__(self, env_file):
        self.env_file = Path(env_file).resolve()
        self.env = read_env(self.env_file)
        self.name = check_name(self.env["STACK_NAME"])
        self.dir = Path(self.env["STACK_DIR"])
        self.url = self.env["EDGE_URL"]
        self.host = self.env["EDGE_HOST"]
        self.port = int(self.env["EDGE_PORT"])
        self.resolve_ip = self.env["EDGE_RESOLVE_IP"]
        self.ca = Path(self.env["EDGE_CA"])
        self.mailpit_url = self.env["MAILPIT_URL"]

    def compose_args(self) -> list:
        args = ["compose", "--env-file", str(self.env_file), "-p", self.name]
        for f in self.env["COMPOSE_FILE"].split(":"):
            args += ["-f", f]
        return args

    def compose(self, *args: str, **kw) -> subprocess.CompletedProcess:
        return docker(*self.compose_args(), *args, **kw)

    def exec(self, service: str, *cmd: str, input: str = None, check: bool = True,
             user: str = None) -> subprocess.CompletedProcess:
        opts = ["-T"] + (["--user", user] if user else [])
        return self.compose("exec", *opts, service, *cmd, input=input, check=check)

    def run_script(self, *cmd: str, **kw) -> subprocess.CompletedProcess:
        """Run a repository script with this instance's environment."""
        env = {**clean_env(), **self.env, "ENV_FILE": str(self.env_file)}
        return subprocess.run(list(cmd), cwd=ROOT, env=env, **kw)


class Kcadm:
    """kcadm.sh inside the instance's keycloak container. The admin password stays inside the container."""

    def __init__(self, stack: Stack):
        self.stack = stack
        self.config = f"/tmp/kcadm-{secrets.token_hex(4)}.config"
        self.logged_in = False

    def login(self) -> None:
        self.stack.exec(
            "keycloak", "sh", "-c",
            '/opt/keycloak/bin/kcadm.sh config credentials --config "$1" --server http://localhost:8080/auth '
            '--realm master --user "$2" --password "$(cat /run/secrets/kc_admin_password)"',
            "sh", self.config, self.stack.env.get("KC_ADMIN", "kcadmin"))
        self.logged_in = True

    def run(self, *args: str, input: str = None, check: bool = True) -> str:
        if not self.logged_in:
            self.login()
        return self.stack.exec("keycloak", "/opt/keycloak/bin/kcadm.sh", *args, "--config", self.config,
                               input=input, check=check).stdout

    def json(self, *args: str):
        return json.loads(self.run(*args) or "null")

    def close(self) -> None:
        if self.logged_in:
            self.stack.exec("keycloak", "rm", "-f", self.config, check=False)
            self.logged_in = False


class Mailpit:
    """The instance's Mailpit HTTP API."""

    def __init__(self, url: str):
        self.url = url.rstrip("/")

    def request(self, method: str, path: str, body: dict = None):
        req = urllib.request.Request(self.url + path, method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=15) as r:
            data = r.read()
        return json.loads(data) if data[:1] in (b"{", b"[") else data.decode()

    def messages(self, to: str = None) -> list:
        if to:
            found = self.request("GET", "/api/v1/search?" + urllib.parse.urlencode({"query": f'to:"{to}"'}))
        else:
            found = self.request("GET", "/api/v1/messages?limit=500")
        return found.get("messages") or []

    def message(self, message_id: str) -> dict:
        return self.request("GET", f"/api/v1/message/{message_id}")

    def wait_for(self, to: str = None, subject: str = None, timeout: float = 30) -> dict:
        """The first matching message in full; raises after the timeout."""
        deadline = time.monotonic() + timeout
        while True:
            for m in self.messages(to):
                if subject is None or re.search(subject, m.get("Subject", "")):
                    return self.message(m["ID"])
            if time.monotonic() > deadline:
                raise AssertionError(f"no mail to={to!r} subject={subject!r} within {timeout}s")
            time.sleep(0.5)

    def clear(self) -> None:
        self.request("DELETE", "/api/v1/messages")


def render(stack: Stack) -> dict:
    return json.loads(stack.compose("config", "--format", "json").stdout)


def check_config(cfg: dict, name: str, bind: str, ports: set, state: Path) -> None:
    """Refuse to start anything that could reach outside the instance."""
    problems = []
    if cfg.get("name") != name:
        problems.append(f"project name renders as {cfg.get('name')!r}")
    for svc, spec in cfg.get("services", {}).items():
        if spec.get("container_name"):
            problems.append(f"{svc}: fixed container_name")
        if spec.get("network_mode") == "host":
            problems.append(f"{svc}: host networking")
        if spec.get("build") and spec.get("image"):
            problems.append(f"{svc}: built image has a fixed tag")
        for p in spec.get("ports") or []:
            if p.get("host_ip") not in (bind, "127.0.0.1") or int(p.get("published") or 0) not in ports:
                problems.append(f"{svc}: published port {p.get('host_ip')}:{p.get('published')} is not allocated; "
                                "the compose file must take it from a ${..._PORT} variable")
    for kind in ("volumes", "networks"):
        for key, spec in (cfg.get(kind) or {}).items():
            if (spec or {}).get("external") or not (spec or {}).get("name", "").startswith(f"{name}_"):
                problems.append(f"{kind[:-1]} {key} is not private to the project")
    for key, spec in (cfg.get("secrets") or {}).items():
        if not str(spec.get("file", "")).startswith(f"{state}/"):
            problems.append(f"secret {key} is not sourced from the instance directory")
    if problems:
        raise StackError("unsafe test stack configuration:\n  " + "\n  ".join(problems))


def prepare(name: str, extra_files: list = ()) -> Stack:
    """Write the instance directory (env file, secrets, override) without starting anything."""
    check_name(name)
    state = base_dir() / name
    state.mkdir(mode=0o700)
    (state / "secrets").mkdir(mode=0o700)
    bind = os.environ.get("STACK_BIND") or "127.0.0.1"
    files = [*COMPOSE_FILES, *(Path(f).resolve() for f in extra_files)]

    # .env.example supplies every variable the compose files expect; placeholders get a random value.
    values = read_env(ROOT / ".env.example")
    values.pop("COMPOSE_FILE", None)
    values = {k: (secrets.token_urlsafe(32) if v == "CHANGE_ME" else v) for k, v in values.items()}
    values["OAUTH2_PROXY_COOKIE_SECRET"] = secret_value("oauth2_proxy_cookie_secret")

    port_vars = {"PUBLIC_PORT", "MAILPIT_PORT"}
    for f in files:
        port_vars.update(re.findall(r"\$\{([A-Z0-9_]*_PORT)\b", f.read_text()))
    port_vars = sorted(port_vars - {"KC_SMTP_PORT"})
    values.update({k: str(p) for k, p in zip(port_vars, free_ports(len(port_vars)))})

    host, port = values["PUBLIC_HOST"], values["PUBLIC_PORT"]
    ip = "127.0.0.1" if bind == "0.0.0.0" else bind
    env_file = state / "env"
    values.update({
        "PUBLIC_HOSTPORT": f"{host}:{port}", "MAILPIT_BIND": "127.0.0.1", "STACK_BIND": bind,
        "STACK_NAME": name, "STACK_DIR": str(state),
        "COMPOSE_PROJECT_NAME": name, "COMPOSE_ENV_FILES": str(env_file),
        "COMPOSE_FILE": ":".join(map(str, files)),
        "EDGE_HOST": host, "EDGE_PORT": port, "EDGE_URL": f"https://{host}:{port}", "EDGE_RESOLVE_IP": ip,
        "EDGE_CA": str(state / "ca.crt"), "MAILPIT_URL": f"http://127.0.0.1:{values['MAILPIT_PORT']}",
        "API_TEST_IMAGE": f"{name}-api-test",
    })
    write_env(env_file, values)
    stack = Stack(env_file)

    # Every secret the files declare is re-sourced from the instance directory.
    lines = ["secrets:"]
    for key in sorted(render(stack).get("secrets") or {}):
        value = values.get(key.upper()) or secret_value(key)
        path = state / "secrets" / key
        path.write_text(value)
        path.chmod(0o444)  # containers run under several uids; the 0700 directory protects the file
        lines.append(f'  {key}: !override {{file: "{path}"}}')
    override = state / "secrets.yml"
    override.write_text("\n".join(lines) + "\n")
    values["COMPOSE_FILE"] = ":".join(map(str, [*files, override]))
    write_env(env_file, values)
    stack = Stack(env_file)

    # Every network the rendered files use gets its own subnet.
    names = sorted(render(stack).get("networks") or {})
    lines = ["networks:"]
    for key, subnet in zip(names, free_subnets(len(names), used_subnets())):
        lines.append(f'  {key}: {{ipam: {{config: [{{subnet: "{subnet}"}}]}}}}')
    subnets = state / "networks.yml"
    subnets.write_text("\n".join(lines) + "\n")
    values["COMPOSE_FILE"] = ":".join(map(str, [*files, override, subnets]))
    write_env(env_file, values)
    stack = Stack(env_file)

    cfg = render(stack)
    check_config(cfg, name, bind, {int(values[k]) for k in port_vars}, state)
    built = [s for s, spec in cfg["services"].items() if spec.get("build")]
    (state / "state.json").write_text(json.dumps({"name": name, "built": built}))
    return stack


def up(label: str = "", extra_files: list = (), keep_on_failure: bool = False, attempts: int = 3) -> Stack:
    for attempt in range(1, attempts + 1):
        name = new_name(label)
        if any(resources(name).values()):
            raise StackError(f"project {name} already exists")
        try:
            stack = prepare(name, extra_files)
        except BaseException:
            shutil.rmtree(base_dir() / name, ignore_errors=True)
            raise
        log = stack.dir / "up.log"
        try:
            with log.open("w") as out:
                p = stack.compose("up", "-d", "--build", "--wait", "--wait-timeout", "600", check=False,
                                  capture_output=False, stdout=out, stderr=subprocess.STDOUT)
            if p.returncode == 0:
                stack.compose("cp", "caddy:/data/caddy/pki/authorities/local/root.crt", str(stack.ca))
                stack.ca.chmod(0o644)
                return stack
            text = log.read_text(errors="replace")
            collision = any(s in text for s in ("port is already allocated", "address already in use", "Pool overlaps"))
            logs = stack.compose("logs", "--no-color", "--tail=60", check=False).stdout
        except BaseException:
            if not keep_on_failure:
                down(name)
            raise
        if not keep_on_failure:
            down(name)
        if not collision or attempt == attempts:
            raise StackError(f"{name} did not start:\n{text[-3000:]}\n{logs[-6000:]}")
    raise StackError("no attempt was made")


def down(target: str) -> None:
    """Remove one instance created by `up`: containers, volumes, networks, built images, instance directory."""
    if os.sep in str(target):
        target = read_env(Path(target))["STACK_NAME"]
    name = check_name(str(target))
    state = base_dir() / name
    if not (state / "env").is_file():
        raise StackError(f"{name}: no instance directory in {base_dir()}; nothing removed")
    stack = Stack(state / "env")
    files = stack.env["COMPOSE_FILE"].split(":")
    if all(Path(f).is_file() for f in files):
        stack.compose("down", "-v", "--remove-orphans", "--timeout", "10")
    else:  # the checkout that created the instance is gone: Compose can still remove by project label
        docker("compose", "-p", name, "down", "-v", "--remove-orphans", "--timeout", "10")
    meta = state / "state.json"
    built = json.loads(meta.read_text())["built"] if meta.is_file() else ["api", "web"]
    for image in [f"{name}-{s}" for s in built] + [f"{name}-api-test"]:
        if docker("image", "inspect", image, check=False).returncode == 0:
            docker("image", "rm", image)
    left = {k: v for k, v in resources(name).items() if v}
    if left:
        raise StackError(f"{name}: resources remain: {left}")
    shutil.rmtree(state)


def main(argv: list) -> int:
    ap = argparse.ArgumentParser(prog="stack.sh", description="isolated live-test stacks")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for cmd in ("up", "run"):
        p = sub.add_parser(cmd)
        p.add_argument("--label", default="")
        p.add_argument("--file", action="append", default=[], help="extra compose override (repeatable)")
        p.add_argument("--keep-on-failure", action="store_true")
        if cmd == "run":
            p.add_argument("command", nargs="+")
    sub.add_parser("down").add_argument("target")
    sub.add_parser("list")
    args = ap.parse_args(argv)
    if args.cmd == "list":
        for d in sorted(base_dir().glob(f"{PREFIX}*")):
            print(f"{d.name}\t{d / 'env'}")
        return 0
    if args.cmd == "down":
        down(args.target)
        print(f"removed {args.target}", file=sys.stderr)
        return 0
    stack = up(args.label, args.file, args.keep_on_failure)
    if args.cmd == "up":
        print(f"up: {stack.name} {stack.url} mailpit {stack.mailpit_url}", file=sys.stderr)
        print(stack.env_file)
        return 0
    try:
        env = {**os.environ, **stack.env, "ENV_FILE": str(stack.env_file), "STACK_ENV": str(stack.env_file)}
        return subprocess.run(args.command, cwd=ROOT, env=env).returncode
    finally:
        down(stack.name)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except StackError as e:
        print(f"stack: {e}", file=sys.stderr)
        sys.exit(1)
