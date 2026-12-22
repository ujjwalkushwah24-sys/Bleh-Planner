import secrets
from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./planner.db"
    app_env: str = "development"
    app_name: str = "Bleh!! Planner"
    app_version: str = "1.3.2"
    # Development gets an ephemeral secret; production must provide one.
    jwt_secret: str | None = None
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60 * 24 * 30
    cors_origins: str = "http://localhost:8000,http://127.0.0.1:8000"
    rate_limit_per_minute: int = 120
    log_level: str = "INFO"

    # Provider-neutral local development client. Production uses the chain below.
    llm_base_url: str = "http://localhost:11434/v1"
    llm_api_key: str = "ollama"
    llm_model: str = "qwen2.5:7b"
    llm_timeout: float = 60.0
    llm_enabled: bool = True

    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    gemini_model: str = "gemini-2.0-flash"
    gemini_api_key: str | None = None
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_model: str = "llama-3.3-70b-versatile"
    groq_api_key: str | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model: str = "openai/gpt-4o-mini"
    openrouter_api_key: str | None = None
    provider_max_retries: int = 1
    provider_cooldown_seconds: float = 30.0

    firebase_project_id: str | None = None
    firebase_credentials_secret: str | None = None
    firebase_credentials_json: str | None = None
    firebase_auth_enabled: bool = False
    legacy_jwt_enabled: bool = True
    student_mode: Literal["teacher_only", "student_shadow", "student_canary", "student_primary"] = "teacher_only"

    max_registered_users: int = 100
    max_concurrent_chats: int = 10
    chat_rate_limit_per_user: int = 30
    request_timeout: float = 60.0

    @model_validator(mode="after")
    def validate_runtime_safety(self) -> "Settings":
        origins = self.cors_origin_list
        if self.app_env == "production":
            if not self.jwt_secret or len(self.jwt_secret) < 48:
                raise ValueError("JWT_SECRET must contain at least 48 characters in production")
            if self.database_url.startswith("sqlite"):
                raise ValueError("DATABASE_URL must use PostgreSQL in production")
            if "*" in origins:
                raise ValueError("CORS_ORIGINS must explicitly list production origins")
        elif not self.jwt_secret:
            self.jwt_secret = secrets.token_urlsafe(48)
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
