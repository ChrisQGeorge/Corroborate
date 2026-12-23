"""Account live tests. They reuse the isolated-stack helper and browser-like flows in tests/stack."""
import shutil
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "stack"))

from realm_fixtures import accounts, browser, realm_setting  # noqa: E402,F401
from stack_fixtures import *  # noqa: E402,F401,F403
from stacklib import StackError  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def keycloak_accepts_logins(kcadm):
    """A new instance can report healthy while sign-in still answers 503; wait until the admin login works."""
    deadline = time.monotonic() + 120
    while True:
        try:
            kcadm.login()
            return
        except StackError:
            if time.monotonic() > deadline:
                raise
            time.sleep(3)

# The unit-test image has no docker: live tests are not collected there.
collect_ignore_glob = [] if shutil.which("docker") else ["test_*_live.py"]
