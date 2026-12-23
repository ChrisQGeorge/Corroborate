# Isolated live-test stacks

A live test runs against its own copy of the development stack: the base compose file, the dev overlay and
`compose.test.yml`. The development stack and its `.env` are not used.

| Command | Effect |
|---|---|
| `tests/stack/stack.sh up [--label NAME]` | build and start an instance, wait until healthy, print its env file |
| `tests/stack/stack.sh down NAME` or `down ENV_FILE` | remove that instance |
| `tests/stack/stack.sh list` | instances that have not been removed |
| `tests/stack/stack.sh run -- CMD...` | up, run `CMD` with the instance environment, down (also after a failure) |
| `tests/stack/run-live.sh PYTEST_ARGS...` | host-side pytest against an instance (a new one unless `STACK_ENV` is set) |

Requirements: docker with Compose 2.24 or later, Python 3.10 or later with `venv`, `openssl` for `export-ca.sh`.

## What an instance owns

- Compose project `cbtest-[label-]<random>`. Other names are refused, including `corroborate`.
- Free host ports, bound to `127.0.0.1`. `STACK_BIND=<address>` publishes the edge on another address; Mailpit stays on
  `127.0.0.1`.
- Its own volumes, networks and built images. Each network gets a /28 subnet from `172.30.0.0/15` that overlaps no
  existing docker network or host route, so parallel instances do not exhaust docker's default address pools.
- A directory under `/tmp/corroborate-stack-<uid>/` (`STACK_BASE` overrides it) holding the generated env file, secrets,
  the CA certificate and `up.log`.

Before anything starts, the rendered configuration is checked: no fixed container names, no external or shared volumes
and networks, no secret from outside the instance directory, no unallocated host port. A new published port in a compose
file must therefore be written as `${SOMETHING_PORT}`; the helper allocates it. New secrets and new variables listed in
`.env.example` need no change here.

`down` removes the containers, volumes, networks and images of one instance and its directory. It never prunes. The
docker build cache is shared and stays.

## Existing tools against an instance

```bash
env_file=$(tests/stack/stack.sh up)
ENV_FILE=$env_file tests/scripts/seed-test-user.sh
ENV_FILE=$env_file tests/scripts/smoke-login.sh
ENV_FILE=$env_file tests/scripts/test.sh --edge
tests/stack/stack.sh down "$env_file"
```

Without `ENV_FILE` these scripts behave as before. `export-ca.sh` is not needed after `up`, which already writes the
certificate to the instance directory.

## Fixtures

`stack_fixtures.py` provides `stack`, `stack_url`, `stack_ca`, `kcadm` (`run`, `json`), `mailpit` (`messages`,
`message`, `wait_for`, `clear`), `stack_exec(service, *cmd)`, `edge_client` and `edge_client_factory` (separate cookie
jars). Tests in this directory get them automatically; elsewhere, add to a `conftest.py`:

```python
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "stack"))
from stack_fixtures import *
```

Name live test files `test_*_live.py`. In this directory they are not collected where docker is absent. Elsewhere they
skip unless `STACK_ENV` is set, and fail instead when `STACK_REQUIRED=1`.

## Mutation runs

To prove that a test detects a broken control, start an instance with an extra override
(`stack.sh up --file broken.yml`), or edit the control in a scratch worktree and run the helper from that worktree.
