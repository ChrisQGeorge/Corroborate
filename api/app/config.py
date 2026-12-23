"""The ONLY module that reads the process environment.

APP_ENV = dev | staging | prod (default dev; the staging/prod compose files set it explicitly).
- dev: every setting may default (convenient local stack).
- staging/prod: NO defaults. A missing/empty required setting fails boot with a clear error, and the
  dev-only hosts (localhost, 127.0.0.1, *.test, wildcards) are rejected.
- Secrets: any setting NAME may instead be supplied as NAME_FILE=/run/secrets/xyz (file contents,
  one trailing newline stripped). NAME_FILE wins over NAME when both are set.
"""
import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import field_validator, model_validator
from pydantic.fields import FieldInfo
from pydantic_settings import BaseSettings, NoDecode, PydanticBaseSettingsSource, SettingsConfigDict

DEV_ALLOWED_HOSTS = ["corroborate.test", "api"]
# Settings that MUST be provided (no default) outside dev. Add new required settings here.
REQUIRED_OUTSIDE_DEV = ("allowed_hosts",)


class _FileSecretsSource(PydanticBaseSettingsSource):
    """NAME_FILE=/path  ->  value of NAME is the file's contents."""

    # required by the ABC; unused
    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        return None, field_name, False

    def __call__(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for name in self.settings_cls.model_fields:
            path = os.environ.get(f"{name.upper()}_FILE")
            if path:
                try:
                    out[name] = Path(path).read_text().removesuffix("\n")
                except OSError as e:
                    raise RuntimeError(f"{name.upper()}_FILE={path}: cannot read ({e.strerror})") from None
        return out


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", case_sensitive=False, extra="ignore")

    app_env: Literal["dev", "staging", "prod"] = "dev"
    # Comma-separated Host header allow-list (TrustedHost). NoDecode: we split it ourselves.
    allowed_hosts: Annotated[list[str] | None, NoDecode] = None

    @field_validator("allowed_hosts", mode="before")
    @classmethod
    def _split_hosts(cls, v: Any) -> Any:
        if isinstance(v, str):
            return [h.strip() for h in v.split(",") if h.strip()]
        return v

    @model_validator(mode="after")
    def _env_rules(self) -> "Settings":
        if self.app_env == "dev":
            if not self.allowed_hosts:
                self.allowed_hosts = list(DEV_ALLOWED_HOSTS)
            return self
        missing = [n.upper() for n in REQUIRED_OUTSIDE_DEV if not getattr(self, n)]
        if missing:
            raise ValueError(
                f"APP_ENV={self.app_env}: missing required setting(s) {', '.join(missing)} "
                f"(set the variable or <NAME>_FILE); there are no defaults outside dev"
            )
        hosts = self.allowed_hosts or []
        bad = [h for h in hosts if h == "*" or h.split(":")[0] in ("localhost", "127.0.0.1")
               or h.endswith(".test") or h.startswith("*")]
        if bad:
            raise ValueError(f"APP_ENV={self.app_env}: ALLOWED_HOSTS contains dev/wildcard entries {bad}")
        return self

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # priority: init > NAME_FILE > NAME (env). No dotenv file: compose injects the environment.
        return (init_settings, _FileSecretsSource(settings_cls), env_settings)


@lru_cache
def get_settings() -> Settings:
    return Settings()
