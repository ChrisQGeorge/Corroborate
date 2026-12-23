"""Settings (api/app/config.py): dev defaults, staging/prod fail-boot, *_FILE secrets, APP_ENV validation."""
import pytest
from pydantic import ValidationError

from app import config
from app.config import DEV_ALLOWED_HOSTS, REQUIRED_OUTSIDE_DEV, Settings

# One valid value per required setting. A NEW required setting must be added here (the guard test below fails otherwise).
VALID = {"allowed_hosts": "corroborate.example,api"}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    import os
    for k in list(os.environ):
        if k.upper() in {"APP_ENV", "ALLOWED_HOSTS"} or k.upper().endswith("_FILE"):
            monkeypatch.delenv(k)


def env(monkeypatch, app_env, **overrides):
    monkeypatch.setenv("APP_ENV", app_env)
    for name, value in {**VALID, **overrides}.items():
        if value is None:
            monkeypatch.delenv(name.upper(), raising=False)
        else:
            monkeypatch.setenv(name.upper(), value)


# ---- dev ---------------------------------------------------------------------------------------
def test_default_env_is_dev():
    assert Settings().app_env == "dev"


def test_dev_defaults_allowed_hosts():
    assert Settings().allowed_hosts == DEV_ALLOWED_HOSTS


def test_dev_defaults_are_a_copy():
    s = Settings()
    s.allowed_hosts.append("mutated")
    assert Settings().allowed_hosts == DEV_ALLOWED_HOSTS


def test_dev_empty_allowed_hosts_falls_back_to_defaults(monkeypatch):
    monkeypatch.setenv("ALLOWED_HOSTS", " , ")
    assert Settings().allowed_hosts == DEV_ALLOWED_HOSTS


def test_dev_explicit_hosts_win_and_may_be_dev_style(monkeypatch):
    monkeypatch.setenv("ALLOWED_HOSTS", "localhost,*.test")
    assert Settings().allowed_hosts == ["localhost", "*.test"]


@pytest.mark.parametrize("raw,expected", [
    ("a.example", ["a.example"]),
    ("a.example,b.example", ["a.example", "b.example"]),
    (" a.example , b.example ,, ", ["a.example", "b.example"]),
])
def test_allowed_hosts_comma_split(monkeypatch, raw, expected):
    env(monkeypatch, "prod", allowed_hosts=raw)
    assert Settings().allowed_hosts == expected


# ---- APP_ENV validation ------------------------------------------------------------------------
@pytest.mark.parametrize("bad", ["production", "Production2", "test", "", "devel", "stage", "PROD "])
def test_app_env_rejects_unknown(monkeypatch, bad):
    monkeypatch.setenv("APP_ENV", bad)
    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.parametrize("good", ["dev", "staging", "prod"])
def test_app_env_accepts_known(monkeypatch, good):
    env(monkeypatch, good)
    assert Settings().app_env == good


@pytest.mark.parametrize("bad", ["PROD", "Staging", "Dev"])
def test_app_env_value_is_case_sensitive(monkeypatch, bad):
    monkeypatch.setenv("APP_ENV", bad)
    with pytest.raises(ValidationError):
        Settings()


# ---- staging / prod fail boot ------------------------------------------------------------------
def test_every_required_setting_has_a_valid_value_here():
    assert set(REQUIRED_OUTSIDE_DEV) <= set(VALID), "add a valid value to VALID for the new required setting"


@pytest.mark.parametrize("app_env", ["staging", "prod"])
@pytest.mark.parametrize("name", REQUIRED_OUTSIDE_DEV)
def test_missing_required_setting_fails_boot(monkeypatch, app_env, name):
    env(monkeypatch, app_env, **{name: None})
    with pytest.raises(ValidationError) as e:
        Settings()
    assert name.upper() in str(e.value)
    assert f"APP_ENV={app_env}" in str(e.value)


@pytest.mark.parametrize("app_env", ["staging", "prod"])
@pytest.mark.parametrize("name", REQUIRED_OUTSIDE_DEV)
@pytest.mark.parametrize("blank", ["", "   ", " , "])
def test_blank_required_setting_fails_boot(monkeypatch, app_env, name, blank):
    env(monkeypatch, app_env, **{name: blank})
    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.parametrize("app_env", ["staging", "prod"])
def test_all_missing_lists_every_name(monkeypatch, app_env):
    monkeypatch.setenv("APP_ENV", app_env)
    with pytest.raises(ValidationError) as e:
        Settings()
    for name in REQUIRED_OUTSIDE_DEV:
        assert name.upper() in str(e.value)


@pytest.mark.parametrize("app_env", ["staging", "prod"])
def test_valid_non_dev_boots_without_dev_defaults(monkeypatch, app_env):
    env(monkeypatch, app_env)
    s = Settings()
    assert s.app_env == app_env
    assert s.allowed_hosts == ["corroborate.example", "api"]
    assert "corroborate.test" not in s.allowed_hosts


@pytest.mark.parametrize("app_env", ["staging", "prod"])
@pytest.mark.parametrize("bad", [
    "*", "*.example.com", "localhost", "localhost:8000", "127.0.0.1", "127.0.0.1:8000",
    "corroborate.test", "foo.test", "ok.example,localhost",
])
def test_dev_hosts_and_wildcards_rejected_outside_dev(monkeypatch, app_env, bad):
    env(monkeypatch, app_env, allowed_hosts=bad)
    with pytest.raises(ValidationError) as e:
        Settings()
    assert "dev/wildcard" in str(e.value)


# ---- *_FILE secrets ----------------------------------------------------------------------------
def test_file_value_is_read(monkeypatch, tmp_path):
    f = tmp_path / "hosts"
    f.write_text("corroborate.example,api\n")
    monkeypatch.setenv("APP_ENV", "prod")
    monkeypatch.setenv("ALLOWED_HOSTS_FILE", str(f))
    assert Settings().allowed_hosts == ["corroborate.example", "api"]


def test_file_wins_over_plain_env(monkeypatch, tmp_path):
    f = tmp_path / "hosts"
    f.write_text("from-file.example")
    env(monkeypatch, "prod", allowed_hosts="from-env.example")
    monkeypatch.setenv("ALLOWED_HOSTS_FILE", str(f))
    assert Settings().allowed_hosts == ["from-file.example"]


def test_init_kwargs_win_over_file(monkeypatch, tmp_path):
    f = tmp_path / "hosts"
    f.write_text("from-file.example")
    monkeypatch.setenv("ALLOWED_HOSTS_FILE", str(f))
    assert Settings(allowed_hosts=["init.example"], app_env="prod").allowed_hosts == ["init.example"]


def test_file_strips_exactly_one_trailing_newline(tmp_path, monkeypatch):
    f = tmp_path / "env"
    f.write_text("staging\n")
    monkeypatch.setenv("APP_ENV_FILE", str(f))
    monkeypatch.setenv("ALLOWED_HOSTS", "corroborate.example")
    assert Settings().app_env == "staging"
    f.write_text("staging\n\n")  # the second newline is data -> not a valid env name
    with pytest.raises(ValidationError):
        Settings()


def test_file_applies_to_any_setting_name(monkeypatch, tmp_path):
    f = tmp_path / "e"
    f.write_text("prod")
    monkeypatch.setenv("APP_ENV_FILE", str(f))
    monkeypatch.setenv("ALLOWED_HOSTS", "corroborate.example")
    assert Settings().app_env == "prod"


def test_file_secret_satisfies_required_outside_dev(monkeypatch, tmp_path):
    f = tmp_path / "h"
    f.write_text("corroborate.example")
    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("ALLOWED_HOSTS_FILE", str(f))
    assert Settings().allowed_hosts == ["corroborate.example"]


def test_empty_file_counts_as_missing_outside_dev(monkeypatch, tmp_path):
    f = tmp_path / "h"
    f.write_text("")
    monkeypatch.setenv("APP_ENV", "prod")
    monkeypatch.setenv("ALLOWED_HOSTS_FILE", str(f))
    with pytest.raises(ValidationError):
        Settings()


def test_unreadable_file_fails_boot_without_leaking_path_contents(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_ENV", "prod")
    monkeypatch.setenv("ALLOWED_HOSTS_FILE", str(tmp_path / "does-not-exist"))
    with pytest.raises(RuntimeError, match="ALLOWED_HOSTS_FILE"):
        Settings()


def test_blank_file_var_is_ignored(monkeypatch):
    monkeypatch.setenv("ALLOWED_HOSTS_FILE", "")
    assert Settings().allowed_hosts == DEV_ALLOWED_HOSTS


def test_dotenv_is_not_read(monkeypatch, tmp_path):
    (tmp_path / ".env").write_text("APP_ENV=prod\n")
    monkeypatch.chdir(tmp_path)
    assert Settings().app_env == "dev"


# ---- get_settings ------------------------------------------------------------------------------
def test_get_settings_is_cached(monkeypatch):
    config.get_settings.cache_clear()
    try:
        assert config.get_settings() is config.get_settings()
    finally:
        config.get_settings.cache_clear()
