from functools import lru_cache
from zoneinfo import ZoneInfo

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration, read from environment variables (or a .env file)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./data/fifteen.db"
    tz: str = "Europe/Belgrade"
    # URL the phone uses to reach this app (LAN or Tailscale hostname); used in ntfy actions.
    public_url: str = "http://localhost:8000"
    ntfy_url: str = "http://localhost:8080"
    ntfy_topic: str = "fifteen-minutes"
    # Optional ntfy access token, if the ntfy server has auth enabled.
    ntfy_token: str | None = None
    # Turn off the 15-minute reminder job (tests, or a second instance).
    reminders_enabled: bool = True

    @property
    def base_url(self) -> str:
        return self.public_url.rstrip("/")

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.tz)


@lru_cache
def get_settings() -> Settings:
    return Settings()
