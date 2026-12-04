"""Настройки проекта из .env."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


def _split(value: str) -> list[str]:
    """'Київ, Львів' -> ['Київ', 'Львів']"""
    items = []
    for item in value.split(","):
        item = item.strip()
        if item:
            items.append(item)
    return items


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    cities: str
    qualify_daily_limit: int = 30
    score_threshold: int = 60
    overpass_urls: str

    llm_api_key: str
    llm_base_url: str
    llm_model: str

    database_url: str

    telegram_bot_token: str
    telegram_chat_id: str

    api_token: str

    check_batch_size: int = 50

    dashboard_origin: str = "http://localhost:5173"

    sender_name: str = ""
    sender_company: str = ""

    @property
    def signature(self) -> str:
        parts = []
        for part in (self.sender_name, self.sender_company):
            if part.strip():
                parts.append(part.strip())
        return ", ".join(parts)

    @property
    def city_list(self) -> list[str]:
        return _split(self.cities)

    @property
    def overpass_url_list(self) -> list[str]:
        return _split(self.overpass_urls)


@lru_cache
def get_settings() -> Settings:
    return Settings()
