"""Application settings loaded from environment variables and validated at startup."""

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

Environment = Literal["development", "test", "production"]

_PLACEHOLDER_SECRETS = {"change-me", "changeme", "secret", "replace-me"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: Environment = "development"
    app_name: str = "Auction Gamer API"
    log_level: str = "INFO"

    database_url: SecretStr
    test_database_url: SecretStr | None = None
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=5, ge=0, le=50)

    jwt_secret: SecretStr
    jwt_algorithm: Literal["HS256"] = "HS256"
    jwt_issuer: str = "auction-gamer-api"
    jwt_audience: str = "auction-gamer-web"
    access_token_ttl_seconds: int = Field(default=900, ge=60, le=3600)
    refresh_token_ttl_seconds: int = Field(default=60 * 60 * 24 * 14, ge=3600)
    session_max_lifetime_seconds: int = Field(default=60 * 60 * 24 * 30, ge=3600)

    refresh_cookie_name: str = "ag_refresh"
    refresh_cookie_path: str = "/api/v1/auth"
    cookie_secure: bool = True
    cookie_samesite: Literal["strict", "lax"] = "strict"

    cors_allowed_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    trusted_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    allowed_hosts: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["localhost"])

    argon2_time_cost: int = Field(default=3, ge=1)
    argon2_memory_cost_kib: int = Field(default=65536, ge=8192)
    argon2_parallelism: int = Field(default=1, ge=1)

    login_rate_limit_attempts: int = Field(default=5, ge=1)
    login_rate_limit_window_seconds: int = Field(default=300, ge=10)
    auth_ip_rate_limit_attempts: int = Field(default=30, ge=1)
    # Room codes are 32 random bits; this caps guesses per signed-in user per login window.
    room_code_rate_limit_attempts: int = Field(default=20, ge=1)

    # Server-side lot clock. Disabled in tests, which drive the clock explicitly. Any number of
    # processes may enable it: a PostgreSQL advisory lock lets exactly one of them run at a time.
    # In production prefer AUCTION_CLOCK_ENABLED=false on API processes plus the dedicated worker
    # (python -m app.auctions.worker).
    auction_clock_enabled: bool = True
    auction_clock_interval_seconds: float = Field(default=0.25, ge=0.05, le=5)
    # LISTEN for auction events committed by any process and wake local WebSocket connections.
    auction_realtime_listen: bool = True
    # Fallback poll for WebSocket delivery if a notification is missed.
    auction_ws_poll_seconds: float = Field(default=1.0, ge=0.1, le=60)
    # CFAI: AI seats bid automatically on the clock leaseholder after expired lots are closed.
    cfai_autobid_enabled: bool = True
    # Simulation batches run inside the request, so both limits bound the work per request.
    # Runs per batch can be lowered but never raised above 20.
    simulation_batch_max_runs: int = Field(default=20, ge=1, le=20)
    # Total lots simulated by one batch (runs x lots per run).
    simulation_batch_max_lot_runs: int = Field(default=4000, ge=1, le=40_000)

    @field_validator("cors_allowed_origins", "trusted_origins", "allowed_hosts", mode="before")
    @classmethod
    def _split_csv(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip().rstrip("/") for item in value.split(",") if item.strip()]
        return value

    @field_validator("jwt_secret")
    @classmethod
    def _strong_secret(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        if len(raw) < 32 or raw.lower() in _PLACEHOLDER_SECRETS:
            raise ValueError("JWT_SECRET must be at least 32 characters and not a placeholder")
        return value

    @model_validator(mode="after")
    def _production_guards(self) -> "Settings":
        if "*" in self.cors_allowed_origins:
            raise ValueError("CORS_ALLOWED_ORIGINS must not contain '*' with credentialed requests")
        if self.environment == "production":
            if not self.cookie_secure:
                raise ValueError("COOKIE_SECURE must be true in production")
            if not self.trusted_origins:
                raise ValueError("TRUSTED_ORIGINS must be set in production")
            if any(
                o.startswith("http://") for o in self.trusted_origins + self.cors_allowed_origins
            ):
                raise ValueError("Production origins must use https")
            if "*" in self.allowed_hosts:
                raise ValueError("ALLOWED_HOSTS must not contain '*' in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
