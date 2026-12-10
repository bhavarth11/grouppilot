"""Settings, read from the environment (or a .env file)."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./grouppilot.db"
    tbo_mode: str = "mock"  # mock | sandbox | live
    tbo_air_base_url: str = "http://localhost:8001"
    tbo_hotel_base_url: str = "http://localhost:8001"
    tbo_client_id: str = "ApiIntegrationNew"
    tbo_username: str = "demo"
    tbo_password: str = "demo"
    tbo_end_user_ip: str = "127.0.0.1"

    # The copilot. Without a key it runs the scripted demo copilot, so the demo never depends on the network.
    anthropic_api_key: str | None = None
    copilot_model: str = "claude-opus-5-5"
    copilot_effort: str = "medium"
    copilot_mode: str = "auto"  # auto (live if a key is set) | live | scripted
    usd_to_inr: float = 88.0  # for the AI cost meter; a fixed demo rate, not a live one

    approval_secret: str = "dev-only-change-me"
    policy_path: str = "policy/policy.yaml"
    seeds_path: str = "seeds"  # relative paths resolve from the repo root
    web_base_url: str = "http://localhost:3000"


@lru_cache
def get_settings() -> Settings:
    return Settings()
