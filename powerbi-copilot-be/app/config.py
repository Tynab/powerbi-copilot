from functools import lru_cache
from typing import Annotated

from pydantic import Field, field_validator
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

    # Optional shared secret. When set, every /api/* call except /api/meta must
    # send it in the X-API-Key header.
    app_api_key: str | None = None

    openai_api_key: str | None = None
    openai_model: str = "gpt-5-mini"
    llm_timeout_seconds: float = Field(default=60, gt=0)
    llm_max_retries: int = Field(default=1, ge=0, le=5)
    # How many LLM-backed requests may run at the same time; extra ones get 429.
    max_concurrent_llm_requests: int = Field(default=4, gt=0)
    # Send sample query rows to the LLM to write answers and insights.
    # False keeps row values on the server; the model then sees column names only.
    llm_send_rows: bool = True

    max_query_rows: int = Field(default=500, gt=0, le=100_000)
    query_timeout_seconds: int = Field(default=20, gt=0, le=600)
    # Longer text/binary cells are cut, and a result stops growing past this many bytes.
    max_cell_chars: int = Field(default=2_000, gt=0)
    max_result_bytes: int = Field(default=5_000_000, gt=0)

    # Optional allow-list of database hosts. Empty = any host except blocked ranges.
    allowed_db_hosts: Annotated[list[str], NoDecode] = []
    # Refuse hosts that resolve to private / loopback addresses (10.x, 192.168.x, 127.x ...).
    # Link-local and cloud metadata addresses (169.254.x, fe80::) are always refused.
    block_private_db_hosts: bool = False

    max_connections: int = Field(default=20, gt=0)
    connection_ttl_minutes: int = Field(default=120, ge=0)
    max_schema_tables: int = Field(default=80, gt=0)

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @field_validator("frontend_origins", "allowed_db_hosts", mode="before")
    @classmethod
    def _parse_csv(cls, value: object) -> list[str]:
        return _split_csv(value)

    @field_validator("app_api_key", "openai_api_key", mode="before")
    @classmethod
    def _blank_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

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
