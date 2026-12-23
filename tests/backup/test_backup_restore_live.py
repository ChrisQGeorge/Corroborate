"""Backup of one instance, restore into a second, empty one, and a login there with the original password.

Run through tests/backup/test-backup-restore.sh. BACKUP_SCRIPT and RESTORE_SCRIPT point the run at altered copies of
the scripts (mutation runs).
"""
import hashlib
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "stack"))
import stacklib  # noqa: E402

if not (os.environ.get("STACK_ENV") or os.environ.get("STACK_REQUIRED") == "1"):
    pytest.skip("live test: run tests/backup/test-backup-restore.sh", allow_module_level=True)

BACKUP = os.environ.get("BACKUP_SCRIPT") or str(ROOT / "scripts" / "backup-keycloak.sh")
RESTORE = os.environ.get("RESTORE_SCRIPT") or str(ROOT / "scripts" / "restore-keycloak.sh")
USER = "backupuser"
EMAIL = f"{USER}@corroborate.test"
PASSWORD = "Bk1-" + secrets.token_urlsafe(18)


def run(*cmd, **kw):
    kw.setdefault("env", stacklib.clean_env())
    return subprocess.run([str(c) for c in cmd], cwd=ROOT, capture_output=True, text=True, timeout=900, **kw)


def compose_flags(stack):
    out = ["--project", stack.name, "--env-file", stack.env_file]
    for f in stack.env["COMPOSE_FILE"].split(":"):
        out += ["-f", f]
    return out


def backup(stack, pubkey, out):
    return run(BACKUP, *compose_flags(stack), "--recipient-file", pubkey, "--out", out)


def restore(stack, home, file, *extra):
    return run(RESTORE, *compose_flags(stack), "--identity-home", home, "--in", file, *extra)


def query(stack, statement, database="keycloak"):
    return stack.exec("keycloak-db", "psql", "-X", "-A", "-t", "-U", "keycloak", "-d", database, "-c",
                      statement).stdout.strip()


def accounts(stack):
    return query(stack, "SELECT id || ' ' || username FROM user_entity ORDER BY 1")


def databases(stack):
    return query(stack, "SELECT datname FROM pg_database WHERE NOT datistemplate ORDER BY 1", "postgres").split()


def with_checksum(path, data):
    path.write_bytes(data)
    Path(f"{path}.sha256").write_text(f"{hashlib.sha256(data).hexdigest()}  {path.name}\n")
    return path


def running(stack, service):
    return bool(stack.compose("ps", "--status", "running", "-q", service).stdout.strip())


@pytest.fixture(scope="module")
def work():
    path = Path(tempfile.mkdtemp(prefix="cbk-"))
    yield path
    for home in path.glob("gpg-*"):
        subprocess.run(["gpgconf", "--homedir", str(home), "--kill", "all"], capture_output=True)
    shutil.rmtree(path)


@pytest.fixture(scope="module")
def keys(work):
    """Two throwaway key pairs: the recipient of the backups and an unrelated one."""
    out = {}
    for label in ("right", "wrong"):
        home = work / f"gpg-{label}"
        home.mkdir(mode=0o700)
        base = ["gpg", "--homedir", home, "--batch", "--pinentry-mode", "loopback", "--passphrase", ""]
        made = run(*base, "--quick-generate-key", f"{label}@backup.test", "future-default", "default", "never")
        assert made.returncode == 0, made.stderr
        pub = work / f"{label}.asc"
        pub.write_text(run("gpg", "--homedir", home, "--armor", "--export", f"{label}@backup.test").stdout)
        out[label] = (home, pub)
    return out


@pytest.fixture(scope="module")
def instances():
    """Names of the instances to remove at the end."""
    names = []
    yield names
    for name in names:
        if (stacklib.base_dir() / name).exists():
            stacklib.down(name)


@pytest.fixture(scope="module")
def source(instances):
    stack = stacklib.up("bk-a")
    instances.append(stack.name)
    stack.env.update(TEST_USER=USER, TEST_USER_PASSWORD=PASSWORD)
    stacklib.write_env(stack.env_file, stack.env)
    for attempt in range(6):  # the admin API can answer 503 for a moment after the health check passes
        seeded = stack.run_script("tests/scripts/seed-test-user.sh", capture_output=True, text=True)
        if seeded.returncode == 0 or "503" not in seeded.stderr:
            break
        time.sleep(5)
    assert seeded.returncode == 0, seeded.stdout + seeded.stderr
    login(stack)  # baseline, and it leaves a stored session for the dump to contain
    return stack


def login(stack):
    env = {**stack.env, "TEST_USER": USER, "TEST_USER_PASSWORD": PASSWORD, "SMOKE_REGISTER": "0"}
    p = run(sys.executable, "-I", "tests/scripts/smoke_login.py", env={**stacklib.clean_env(), **env})
    assert p.returncode == 0, p.stdout + p.stderr


@pytest.fixture(scope="module")
def made(source, keys, work):
    """The backup of the source instance, and what the source held."""
    out = work / "backups"
    p = backup(source, keys["right"][1], out)
    assert p.returncode == 0, p.stderr
    files = sorted(out.iterdir())
    dumps = [f for f in files if f.name.endswith(".dump.gpg")]
    assert len(dumps) == 1 and files == [dumps[0], Path(f"{dumps[0]}.sha256")], files
    user_id = query(source, f"SELECT id FROM user_entity WHERE username = '{USER}'")
    assert user_id and query(source, "SELECT count(*) FROM offline_user_session") != "0"
    return {"file": dumps[0], "stdout": p.stdout, "user_id": user_id}


def test_backup_file_is_encrypted_and_private(made, keys):
    file = made["file"]
    data = file.read_bytes()
    for plain in (EMAIL.encode(), USER.encode(), b"user_entity", b"PGDMP"):
        assert plain not in data
    packets = run("gpg", "--homedir", keys["right"][0], "--batch", "--list-packets", file).stdout
    assert ":pubkey enc packet:" in packets
    assert file.stat().st_mode & 0o777 == 0o600
    assert Path(f"{file}.sha256").stat().st_mode & 0o777 == 0o600
    assert made["stdout"] == f"{file} {len(data)} bytes\n"


def test_backup_with_unusable_key_leaves_nothing(source, work):
    bad = work / "not-a-key.asc"
    bad.write_text("not a key\n")
    for key in (bad, work / "missing.asc"):
        out = work / f"bad-{key.stem}"
        p = backup(source, key, out)
        assert p.returncode != 0
        assert not out.exists() or not list(out.iterdir())


def test_backup_with_stopped_database_leaves_nothing(source, made, keys, work):
    source.compose("stop", "keycloak-db")
    try:
        out = work / "stopped"
        p = backup(source, keys["right"][1], out)
        assert p.returncode != 0
        assert list(out.iterdir()) == []
    finally:
        source.compose("start", "keycloak-db")


@pytest.fixture(scope="module")
def target(source, made, keys, instances):
    """An empty second instance, restored from the backup after the source is gone."""
    client_secret = (Path(source.dir) / "secrets" / "oauth2_proxy_client_secret").read_text()
    address = {k: source.env[k] for k in ("PUBLIC_PORT", "PUBLIC_HOSTPORT", "EDGE_PORT", "EDGE_URL")}
    stacklib.down(source.name)

    name = stacklib.new_name("bk-b")
    instances.append(name)
    stack = stacklib.prepare(name)
    # The restored realm holds the public address and the client secret of the source.
    stack.env.update(address)
    stacklib.write_env(stack.env_file, stack.env)
    path = stack.dir / "secrets" / "oauth2_proxy_client_secret"
    path.chmod(0o600)
    path.write_text(client_secret)
    path.chmod(0o444)

    p = restore(stack, keys["right"][0], made["file"])
    assert p.returncode == 0, p.stderr
    return stack


def test_restore_keeps_the_account_and_drops_sessions(target, made):
    assert query(target, f"SELECT id FROM user_entity WHERE username = '{USER}'") == made["user_id"]
    assert query(target, "SELECT count(*) FROM offline_user_session") == "0"
    assert databases(target) == ["keycloak", "postgres"]


def test_original_password_logs_in_after_restore(target):
    target.compose("up", "-d", "--build", "--wait", "--wait-timeout", "600")
    target.compose("cp", "caddy:/data/caddy/pki/authorities/local/root.crt", str(target.ca))
    login(target)


@pytest.fixture(scope="module")
def marked(target):
    """A change made after the restore; every refused or failed restore has to keep it."""
    query(target, "UPDATE user_entity SET first_name = 'changed-after-restore' "
                  f"WHERE username = '{USER}'")
    return target


def assert_untouched(stack):
    assert query(stack, f"SELECT first_name FROM user_entity WHERE username = '{USER}'") == "changed-after-restore"
    assert databases(stack) == ["keycloak", "postgres"]
    assert running(stack, "keycloak")


def test_non_empty_database_needs_replace(marked, made, keys):
    p = restore(marked, keys["right"][0], made["file"])
    assert p.returncode == 3, p.stderr
    assert_untouched(marked)


@pytest.mark.parametrize("damage", ["flipped-byte", "truncated", "checksum-mismatch", "no-checksum", "wrong-key",
                                    "not-a-dump"])
def test_bad_input_changes_nothing(marked, made, keys, work, damage):
    data = made["file"].read_bytes()
    home = keys["right"][0]
    file = work / f"{damage}.dump.gpg"
    if damage == "flipped-byte":
        middle = len(data) // 2
        with_checksum(file, data[:middle] + bytes([data[middle] ^ 1]) + data[middle + 1:])
    elif damage == "truncated":
        with_checksum(file, data[: len(data) // 2])
    elif damage == "checksum-mismatch":
        with_checksum(file, data)
        Path(f"{file}.sha256").write_text("0" * 64 + "\n")
    elif damage == "no-checksum":
        file.write_bytes(data)
    elif damage == "wrong-key":
        with_checksum(file, data)
        home = keys["wrong"][0]
    else:  # a well-encrypted file that pg_restore rejects
        p = subprocess.run(["gpg", "--homedir", str(home), "--batch", "--trust-model", "always",
                            "--recipient-file", str(keys["right"][1]), "--encrypt"],
                           input=b"not a database dump\n", capture_output=True, check=True)
        with_checksum(file, p.stdout)
    p = restore(marked, home, file, "--replace")
    assert p.returncode == 1, p.stderr
    assert_untouched(marked)


def test_replace_overwrites_a_non_empty_database(marked, made, keys):
    p = restore(marked, keys["right"][0], made["file"], "--replace")
    assert p.returncode == 0, p.stderr
    assert query(marked, f"SELECT first_name FROM user_entity WHERE username = '{USER}'") != "changed-after-restore"
    assert accounts(marked).count(USER) == 1
    assert databases(marked) == ["keycloak", "postgres"]
    login(marked)
