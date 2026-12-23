"""Secret rotation (scripts/rotate-secrets.sh) against an instance of its own: every rotated value changes, the old
values are refused, sessions end, and login works with the new ones, before and after the master realm is hardened."""
import shutil

import pytest

import stacklib

KEYS = ["KC_DB_PASSWORD", "VALKEY_PASSWORD", "OAUTH2_PROXY_CLIENT_SECRET", "OAUTH2_PROXY_COOKIE_SECRET",
        "KC_SEED_CLIENT_SECRET", "KC_ADMIN_PASSWORD"]


@pytest.fixture(scope="module")
def own():
    """A separate instance: rotation replaces credentials that other tests hold."""
    if not shutil.which("docker"):
        pytest.fail("docker is required")
    stack = stacklib.up(label="rotate")
    try:
        run(stack, "tests/scripts/seed-test-user.sh")
        yield stack
    finally:
        stacklib.down(stack.name)


def run(stack, *cmd):
    p = stack.run_script(*cmd, capture_output=True, text=True, timeout=900)
    assert p.returncode == 0, f"{cmd[0]} failed:\n{p.stdout[-3000:]}\n{p.stderr[-3000:]}"
    return p.stdout + p.stderr


def mounted(stack):
    secrets = stacklib.render(stack)["secrets"]
    return {k: open(secrets[k.lower()]["file"]).read() for k in KEYS}


def db_accepts(stack, password):
    # by host name: the socket and loopback connections of the database image are trusted
    p = stack.exec("keycloak-db", "sh", "-c", 'read -r PGPASSWORD; export PGPASSWORD; '
                   'exec psql -h keycloak-db -U keycloak -d keycloak -c "select 1"', input=password + "\n", check=False)
    return p.returncode == 0


def valkey_accepts(stack, password):
    p = stack.exec("valkey", "sh", "-c", 'read -r REDISCLI_AUTH; export REDISCLI_AUTH; exec valkey-cli ping',
                   input=password + "\n", check=False)
    return "PONG" in p.stdout


def client_secret_accepted(stack, client, secret, realm):
    p = stack.exec("keycloak", "sh", "-c",
                   'read -r KC_CLI_CLIENT_SECRET; export KC_CLI_CLIENT_SECRET; exec /opt/keycloak/bin/kcadm.sh config '
                   'credentials --config /tmp/probe.config --server http://localhost:8080/auth --realm "$1" '
                   '--client "$2"', "sh", realm, client, input=secret + "\n", check=False)
    return p.returncode == 0


def admin_accepts(stack, password):
    p = stack.exec("keycloak", "sh", "-c",
                   'read -r KC_CLI_PASSWORD; export KC_CLI_PASSWORD; exec /opt/keycloak/bin/kcadm.sh config '
                   'credentials --config /tmp/probe.config --server http://localhost:8080/auth --realm master '
                   '--user kcadmin', input=password + "\n", check=False)
    return p.returncode == 0


def session_keys(stack):
    p = stack.exec("valkey", "sh", "-c",
                   'REDISCLI_AUTH="$(cat /run/secrets/valkey_password)" exec valkey-cli dbsize')
    return int(p.stdout.split()[-1])


def keycloak_sessions(stack):
    k = stacklib.Kcadm(stack)
    try:
        return k.json("get", "client-session-stats", "-r", "corroborate")
    finally:
        k.close()


def test_rotation_replaces_every_secret_and_ends_sessions(own):
    run(own, "tests/scripts/smoke-login.sh")
    run(own, "tests/scripts/smoke-login.sh")  # leave sessions behind whatever the script logs out
    old, old_env = mounted(own), dict(own.env)
    assert db_accepts(own, old["KC_DB_PASSWORD"])
    assert valkey_accepts(own, old["VALKEY_PASSWORD"])
    assert admin_accepts(own, old["KC_ADMIN_PASSWORD"])
    own.exec("valkey", "sh", "-c",
             'REDISCLI_AUTH="$(cat /run/secrets/valkey_password)" valkey-cli set rotation-canary 1')

    out = run(own, "scripts/rotate-secrets.sh")

    new, env = mounted(own), stacklib.read_env(own.env_file)
    for key in KEYS:
        assert new[key] != old[key], f"{key} was not replaced"
        assert env[key] == new[key], f"{key}: env file and secret file differ"
    assert env["TEST_USER_PASSWORD"] != old_env["TEST_USER_PASSWORD"]
    for value in [*old.values(), *new.values(), env["TEST_USER_PASSWORD"]]:
        assert value not in out, "the script printed a secret"
    assert not db_accepts(own, old["KC_DB_PASSWORD"]) and db_accepts(own, new["KC_DB_PASSWORD"])
    assert not valkey_accepts(own, old["VALKEY_PASSWORD"]) and valkey_accepts(own, new["VALKEY_PASSWORD"])
    assert not admin_accepts(own, old["KC_ADMIN_PASSWORD"]) and admin_accepts(own, new["KC_ADMIN_PASSWORD"])
    assert session_keys(own) == 0, "proxy sessions survived"
    assert keycloak_sessions(own) == [], "Keycloak sessions survived"
    k = stacklib.Kcadm(own)
    own.env = env
    try:
        clients = k.json("get", "clients", "-r", "master", "--fields", "clientId")
        assert not [c for c in clients if c["clientId"].startswith("tmp-")], "temporary admin client left behind"
    finally:
        k.close()
    assert not own.env_file.with_name(own.env_file.name + ".before-rotation").exists()
    # login end to end needs the new proxy client secret on both sides and the new test user password
    run(own, "tests/scripts/smoke-login.sh")


def test_rotation_after_the_master_realm_is_hardened(own):
    own.env = stacklib.read_env(own.env_file)
    run(own, "scripts/harden-master-realm.sh")
    old = mounted(own)
    run(own, "scripts/rotate-secrets.sh")
    new = mounted(own)
    assert new["KC_SEED_CLIENT_SECRET"] != old["KC_SEED_CLIENT_SECRET"]
    assert client_secret_accepted(own, "corroborate-seed", new["KC_SEED_CLIENT_SECRET"], "master")
    assert not client_secret_accepted(own, "corroborate-seed", old["KC_SEED_CLIENT_SECRET"], "master")
    own.env = stacklib.read_env(own.env_file)
    run(own, "scripts/harden-master-realm.sh", "--check")
    run(own, "tests/scripts/smoke-login.sh")


def test_refuses_a_non_development_stack(own, tmp_path):
    env_file = tmp_path / "env"
    env_file.write_text("COMPOSE_FILE=docker-compose.yml:docker-compose.prod.yml\n")
    p = own.run_script("env", "-u", "COMPOSE_FILE", f"ENV_FILE={env_file}", "scripts/rotate-secrets.sh",
                       capture_output=True, text=True)
    assert p.returncode == 2 and "development stacks only" in p.stderr
