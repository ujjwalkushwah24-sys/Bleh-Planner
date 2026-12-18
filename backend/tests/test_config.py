import os
import sys

import pytest
from pydantic import ValidationError

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.config import Settings


def test_production_settings_require_non_sqlite_database_and_long_jwt_secret():
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            app_env="production",
            database_url="sqlite:///./planner.db",
            jwt_secret="x" * 48,
            cors_origins="https://planner.example",
        )

    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            app_env="production",
            database_url="postgresql://planner@example/db",
            cors_origins="https://planner.example",
        )


def test_production_settings_reject_wildcard_cors():
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            app_env="production",
            database_url="postgresql://planner@example/db",
            jwt_secret="x" * 48,
            cors_origins="*",
        )


def test_openrouter_provider_defaults_are_available_for_fallback():
    config = Settings(_env_file=None)

    assert config.openrouter_base_url == "https://openrouter.ai/api/v1"
    assert config.openrouter_model
    assert config.openrouter_api_key is None


def test_beta_defaults_are_conservative_and_student_starts_teacher_only():
    config = Settings(_env_file=None)

    assert config.max_registered_users == 100
    assert config.max_concurrent_chats == 10
    assert config.chat_rate_limit_per_user == 30
    assert config.request_timeout == 60.0
    assert config.student_mode == "teacher_only"
