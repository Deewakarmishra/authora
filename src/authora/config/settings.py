"""Typed application settings sourced from environment variables / .env.

Every field has a safe default that lets the platform boot in mock mode
without any real third-party credentials, so the demo works out of the box.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Strongly typed runtime configuration."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Application ---
    app_env: Literal["development", "staging", "production"] = "development"
    app_name: str = "authora"
    app_host: str = Field(default="127.0.0.1")
    app_port: int = 8000
    app_base_url: str = "http://localhost:8000"
    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "console"

    # --- Security ---
    fernet_key: str = "__PLACEHOLDER__"
    session_secret: str = "__PLACEHOLDER__"

    # --- Database ---
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "authora"
    postgres_user: str = "postgres"
    postgres_password: str = ""
    postgres_pool_size: int = 5
    postgres_pool_max_overflow: int = 10

    # --- Redis / RQ (production async path) ---
    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_password: str = ""
    redis_db: int = 0
    rq_queue_default: str = "authora:default"

    # --- Connector mode ---
    connector_mode: Literal["mock", "live"] = "mock"

    # --- Agent providers ---
    use_llm: bool = False
    anthropic_api_key: str = "__PLACEHOLDER__"
    anthropic_model: str = "claude-sonnet-4-6"

    # --- Prior-auth / scoring policy knobs ---
    auto_min_confidence: float = 0.60  # below this (sparse chart), route to staff
    band_high_coverage: float = 0.999  # required-criteria coverage for a HIGH approval band
    appeal_overturn_min: float = 0.60  # overturn likelihood above which an appeal auto-drafts
    evidence_vector_floor: float = 0.90  # vector similarity must clear this to bind a citation
    policy_vector_floor: float = 0.50  # vector similarity to accept a free-text policy match
    calibration_bins: int = 5  # reliability-curve buckets for the calibration report

    # --- Live connectors ---
    ehr_provider: Literal["mock", "epic", "cerner", "hl7v2"] = "mock"
    ehr_api_key: str = "__PLACEHOLDER__"
    payer_provider: Literal["mock", "availity", "x12_278"] = "mock"
    payer_api_key: str = "__PLACEHOLDER__"

    # --- Demo seed ---
    demo_brand_slug: str = "northstar"
    demo_admin_email: str = "admin@authora.demo"
    demo_admin_password: str = "demo-admin-password"

    # ---- derived helpers ----

    @property
    def database_url(self) -> str:
        pw = f":{self.postgres_password}" if self.postgres_password else ""
        return (
            f"postgresql+psycopg2://{self.postgres_user}{pw}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def server_url(self) -> str:
        """Connection URL to the `postgres` maintenance DB (for CREATE DATABASE)."""
        pw = f":{self.postgres_password}" if self.postgres_password else ""
        return f"postgresql+psycopg2://{self.postgres_user}{pw}" f"@{self.postgres_host}:{self.postgres_port}/postgres"

    @property
    def redis_url(self) -> str:
        auth = f":{self.redis_password}@" if self.redis_password else ""
        return f"redis://{auth}{self.redis_host}:{self.redis_port}/{self.redis_db}"

    @property
    def is_mock(self) -> bool:
        return self.connector_mode == "mock"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached Settings instance. Tests clear via ``get_settings.cache_clear()``."""

    return Settings()
