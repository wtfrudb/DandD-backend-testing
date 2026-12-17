import os
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

APP_DATA_DIR = Path(
    os.getenv("LOCALAPPDATA", Path.home())
) / "DnDCombatTracker"

APP_DATA_DIR.mkdir(parents=True, exist_ok=True)

DATABASE_PATH = APP_DATA_DIR / "dnd.db"


class Settings(BaseSettings):
    DATABASE_URL: str = URL.create(
        "sqlite+aiosqlite",
        database=DATABASE_PATH.as_posix()
    ).render_as_string(hide_password=False)

    CORS_ORIGINS: list[str] = []
    DEBUG: bool = False

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8"
    )

settings = Settings()