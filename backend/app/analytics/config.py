"""Snowflake connection settings, separate from the application settings.

They use their own SNOWFLAKE_ prefix and are read only by the analytics commands, so a missing
or wrong Snowflake value can never stop the API from starting. The integration is disabled
unless SNOWFLAKE_ENABLED=true and every required value is present.
"""

from dataclasses import dataclass
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

REQUIRED = ("account", "user", "role", "warehouse", "database")


class SnowflakeSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SNOWFLAKE_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    enabled: bool = False
    account: str | None = None
    user: str | None = None
    # Key-pair authentication is preferred for a service user; a password is a fallback.
    private_key_path: Path | None = None
    private_key_passphrase: SecretStr | None = None
    password: SecretStr | None = None
    role: str | None = None
    warehouse: str | None = None
    database: str | None = None
    raw_schema: str = "RAW"
    login_timeout_seconds: int = Field(default=10, ge=1, le=120)
    network_timeout_seconds: int = Field(default=30, ge=1, le=600)
    batch_rows: int = Field(default=500, ge=1, le=10_000)
    # Read side (Phase 11D analytics API). Each dashboard query is bounded by this timeout and
    # answers are cached in process so repeated views do not wake the warehouse.
    query_timeout_seconds: int = Field(default=20, ge=1, le=120)
    cache_seconds: int = Field(default=300, ge=0, le=3600)
    # Cortex insights stay off unless a model is named, for example llama3.1-8b.
    cortex_model: str | None = Field(default=None, pattern=r"^[A-Za-z0-9._-]{1,64}$")


@dataclass(frozen=True)
class ConfigStatus:
    state: str  # DISABLED, MISCONFIGURED or CONFIGURED
    missing: tuple[str, ...] = ()

    @property
    def usable(self) -> bool:
        return self.state == "CONFIGURED"


def config_status(s: SnowflakeSettings) -> ConfigStatus:
    """Never connects. CONFIGURED only means every value is present, not that it works."""
    if not s.enabled:
        return ConfigStatus("DISABLED")
    missing = [f"SNOWFLAKE_{k.upper()}" for k in REQUIRED if not getattr(s, k)]
    if s.private_key_path is None and s.password is None:
        missing.append("SNOWFLAKE_PRIVATE_KEY_PATH or SNOWFLAKE_PASSWORD")
    if s.private_key_path is not None and not s.private_key_path.is_file():
        missing.append("SNOWFLAKE_PRIVATE_KEY_PATH (file not found)")
    return ConfigStatus("MISCONFIGURED", tuple(missing)) if missing else ConfigStatus("CONFIGURED")
