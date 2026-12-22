from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central typed application configuration."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "DataPilot X"
    app_env: Literal["development", "staging", "production", "test"] = "development"
    app_debug: bool = False
    api_v1_prefix: str = "/api/v1"

    database_url: str = Field(
        default="postgresql+psycopg://datapilot:change_me_in_env@localhost:5432/datapilotx"
    )
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/1"

    s3_endpoint_url: str = "http://localhost:9000"
    s3_bucket_quarantine: str = "datapilotx-quarantine"
    s3_bucket_artifacts: str = "datapilotx-artifacts"
    s3_region: str = "us-east-1"
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""
    storage_local_root: str = "./storage"

    # Ingestion & Parser Security Limits
    max_upload_bytes: int = 25 * 1024 * 1024
    max_xlsx_uncompressed_bytes: int = 100 * 1024 * 1024
    max_xlsx_compression_ratio: int = 100
    max_xlsx_entries: int = 500
    max_dataset_rows: int = 250_000
    max_dataset_columns: int = 500
    max_xlsx_worksheets: int = 20
    parser_timeout_seconds: int = 30
    workspace_storage_quota_bytes: int = 500 * 1024 * 1024
    upload_token_expire_minutes: int = 15
    ingestion_inline_fallback: bool = True

    secret_key: str = ""
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "datapilotx"
    jwt_audience: str = "datapilotx-api"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 14
    password_reset_expire_minutes: int = 30
    email_verification_expire_hours: int = 24
    email_verification_required: bool = False
    auth_cookie_secure: bool = False

    rate_limit_enabled: bool = True
    rate_limit_auth_requests: int = 20
    rate_limit_auth_window_seconds: int = 60

    cors_allowed_origins: str = "http://localhost:3000"

    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "json"

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_allowed_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
