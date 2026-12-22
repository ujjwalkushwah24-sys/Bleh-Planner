import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("LLM_ENABLED", "false")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_health_planner.db")
os.environ.setdefault("JWT_SECRET", "test-secret-for-health-only-1234567890")

from fastapi.testclient import TestClient

from app.main import app


def test_public_meta_exposes_only_branded_build_metadata():
    with TestClient(app) as client:
        response = client.get("/meta")

    assert response.status_code == 200
    assert response.json() == {"name": "Bleh!! Planner", "version": "1.3.2"}


def test_health_does_not_disclose_provider_configuration_or_secrets():
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] in {"ok", "degraded"}
    assert body["database"] in {"ok", "unavailable"}
    assert "llm_base_url" not in body
    assert "llm_model" not in body
    assert "llm_api_key" not in body
    assert "firebase_credentials" not in body
    assert "jwt_secret" not in body
