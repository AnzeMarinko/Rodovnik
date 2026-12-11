"""Application settings."""

from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="MATRICULA_", env_file=".env", extra="ignore"
    )

    data_dir: Path = Path("data")
    gemini_api_key: SecretStr | None = None
    target_surnames: list[str] = []
    villages: list[str] = []
    house_numbers: list[str] = []
    gemini_model: str = "gemini-2.5-flash"

    @property
    def database_path(self) -> Path:
        return self.data_dir / "matricula.db"
