"""
config.py — Application Settings
=================================
Uses pydantic-settings to load configuration from environment variables.

WHY PYDANTIC-SETTINGS (not os.getenv):
- Type validation at startup: if DATABASE_URL is missing, the app crashes
  immediately with a clear error — not later when the first DB query runs.
- Dotenv support built-in: reads .env files automatically.
- Immutable after creation: settings can't be accidentally modified at runtime.

INTERVIEW NOTE: The Settings class is instantiated once (via lru_cache) and
shared across the entire app. This is the "singleton pattern" without the
boilerplate.
"""

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    All app configuration lives here. Values are loaded from:
    1. Environment variables (highest priority)
    2. .env file (fallback)

    pydantic-settings automatically maps UPPER_CASE env vars to
    lower_case Python attributes.
    """

    # The PostgreSQL connection string.
    # pydantic-settings will look for a DATABASE_URL env var.
    # No default = app won't start without it (fail-fast).
    database_url: str

    # asyncpg connection pool size.
    # min_size=5: keep 5 connections always open (avoids cold-start latency).
    # max_size=20: allow up to 20 concurrent DB connections under load.
    # Neon free tier allows 50 connections, so 20 is safe.
    db_min_pool_size: int = 5
    db_max_pool_size: int = 20

    # model_config tells pydantic-settings HOW to load values.
    # env_file=".env": look for a .env file in the working directory.
    # env_file_encoding="utf-8": handle special characters in values.
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
    )


@lru_cache()
def get_settings() -> Settings:
    """
    Returns the singleton Settings instance.

    WHY lru_cache:
    - Settings reads from disk (.env file) and environment variables.
    - We only want to do this ONCE, not on every request.
    - lru_cache memoizes the result: first call creates Settings(),
      all subsequent calls return the cached instance.
    - This is Python's standard way to implement a singleton.
    """
    return Settings()
