import logging
import secrets
from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    """App settings, read from environment variables and `.env`.

    Tests build `Settings(_env_file=None, ...)` so they never read `.env`.
    """

    # env_ignore_empty: an empty value (e.g. `GEMINI_MODEL=`) means "use the default".
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", env_ignore_empty=True
    )

    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.1-flash-lite"
    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60
    database_url: str = "sqlite:///./orders.db"

    @model_validator(mode="after")
    def _default_jwt_secret(self) -> "Settings":
        if not self.jwt_secret:
            self.jwt_secret = secrets.token_urlsafe(32)
            logger.warning("JWT_SECRET is empty: using a random secret, tokens reset on restart")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
