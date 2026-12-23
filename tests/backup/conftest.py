import shutil

# The unit-test image has no docker: the live test is not collected there.
collect_ignore_glob = [] if shutil.which("docker") else ["test_*_live.py"]
