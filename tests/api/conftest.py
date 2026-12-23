"""Pin the environment BEFORE `app.main` is imported (it builds Settings at import time).

Unit tests run as APP_ENV=dev with no ALLOWED_HOSTS, so the dev defaults are what the app under test uses.
Settings tests build their own `Settings()` objects from a scrubbed environment (see test_config.py).
"""
import os

for _k in list(os.environ):
    if _k.upper() in {"APP_ENV", "ALLOWED_HOSTS"} or _k.upper().endswith("_FILE"):
        os.environ.pop(_k)
os.environ["APP_ENV"] = "dev"
