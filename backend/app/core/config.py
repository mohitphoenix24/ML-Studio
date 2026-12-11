from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="XGB_", env_file=".env", extra="ignore")

    artifacts_dir: Path = PROJECT_ROOT / "models"
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    max_batch_size: int = 1000


settings = Settings()
