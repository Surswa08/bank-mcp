"""Central settings. Every value can be overridden with a BANK_* env var or a .env file."""
from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="BANK_", env_file=".env", extra="ignore")

    environment: str = "local"

    # --- data source -------------------------------------------------------
    data_source: Literal["json", "db"] = "json"
    json_path: str = "data/sample"  # local directory or s3://bucket/prefix
    database_url: str = "sqlite:///data/bank.db"  # any SQLAlchemy URL (Postgres/RDS, MySQL, ...)
    cache_ttl_seconds: int = 60

    # --- security ----------------------------------------------------------
    api_key: str | None = None  # required in X-API-Key / Bearer when set
    origin_verify: str | None = None  # secret header injected by CloudFront
    cors_origins: str = "*"

    # --- fraud engine ------------------------------------------------------
    fraud_alert_threshold: float = 60.0
    high_risk_countries: str = "IR,KP,MM"  # configurable; default = FATF call-for-action list
    home_country: str | None = None  # defaults to the organization's country

    # --- Streamlit / client ------------------------------------------------
    backend_mode: Literal["local", "api"] = "local"
    api_base_url: str = "http://localhost:8000"

    @property
    def high_risk_set(self) -> set[str]:
        return {c.strip().upper() for c in self.high_risk_countries.split(",") if c.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()
