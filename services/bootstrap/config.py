from __future__ import annotations

from functools import lru_cache
from uuid import UUID

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from services.bootstrap.paths import ENV_FILE

_env_files = [str(ENV_FILE)] if ENV_FILE.is_file() else []


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=_env_files, extra="ignore")

    environment: str = "development"
    dev_auth_mode: bool = False
    dev_tenant_id: UUID | None = None
    internal_service_token: str = Field(min_length=8)
    database_url: str = Field(
        default="postgresql+asyncpg://vyapaar:vyapaar@localhost:5433/inventory_db"
    )
    redis_url: str = "redis://localhost:6379/0"
    rabbitmq_url: str = "amqp://guest:guest@127.0.0.1:5672/"
    media_root: str = "data/media"
    cloudinary_url: str = ""
    cloudinary_api_key: str = ""
    cloudinary_api_secret: str = ""
    cloudinary_folder: str = ""
    cors_origins: str = "http://localhost:3000"
    http_host: str = "0.0.0.0"
    http_port: int = 8000
    log_level: str = "INFO"

    @model_validator(mode="after")
    def validate_dev_auth(self) -> Settings:
        if self.environment.lower() == "production" and self.dev_auth_mode:
            raise ValueError("DEV_AUTH_MODE cannot be enabled when ENVIRONMENT=production")
        if self.dev_auth_mode and self.dev_tenant_id is None:
            raise ValueError("DEV_TENANT_ID is required when DEV_AUTH_MODE is enabled")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"

    @property
    def inventory_http_base_url(self) -> str:
        return f"http://127.0.0.1:{self.http_port}"


@lru_cache
def get_settings() -> Settings:
    return Settings()