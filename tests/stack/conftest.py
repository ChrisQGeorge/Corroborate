import shutil

from stack_fixtures import *  # noqa: F401,F403

# The unit-test image has no docker: live tests are not collected there.
collect_ignore_glob = [] if shutil.which("docker") else ["test_*_live.py"]
