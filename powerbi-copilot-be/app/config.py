from functools import lru_cache
from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


def _split_csv(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return [str(item).strip() for item in value if str(item).strip()]  # type: ignore[union-attr]


class Settings(BaseSettings):
    app_name: str = "Data Augmented BI Copilot"
    # One or more origins, comma separated. FRONTEND_ORIGIN is kept for older .env files.
    frontend_origins: Annotated[list[str], NoDecode] = ["http://localhost:3000", "http://127.0.0.1:3000"]
    frontend_origin: str | None = None
    openai_api_key: str | None = None
    openai_model: str = "gpt-5-mini"
    max_query_rows: int = 500
    query_timeout_seconds: int = 20
    # Optional allow-list of database hosts the backend may connect to.
    # Empty means any host the user types (fine for a local, single-user setup).
    allowed_db_hosts: Annotated[list[str], NoDecode] = []
    max_connections: int = 20
    connection_ttl_minutes: int = 120
    max_schema_tables: int = 80

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @field_validator("frontend_origins", "allowed_db_hosts", mode="before")
    @classmethod
    def _parse_csv(cls, value: object) -> list[str]:
        return _split_csv(value)

    @property
    def cors_origins(self) -> list[str]:
        origins = list(self.frontend_origins)
        if self.frontend_origin and self.frontend_origin not in origins:
            origins.append(self.frontend_origin)
        return origins

    @property
    def copilot_mode(self) -> str:
        return "openai" if self.openai_api_key else "heuristic"


@lru_cache
def get_settings() -> Settings:
    return Settings()
