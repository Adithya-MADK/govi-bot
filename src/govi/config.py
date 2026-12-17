from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    database_url: str = "postgresql+psycopg://govi:govi@localhost:5433/govibot"
    user_agent: str = "GoviBot/0.1 (research project; polite 1 req/s)"
    telegram_bot_token: SecretStr = SecretStr("")
    raw_dir: Path = ROOT / "data" / "raw"
    config_dir: Path = ROOT / "config"


settings = Settings()
