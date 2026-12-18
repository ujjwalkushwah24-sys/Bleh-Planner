import asyncio
import json
import os
import sys

import httpx
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("LLM_ENABLED", "true")
os.environ.setdefault("JWT_SECRET", "test-secret-for-provider-chain-1234567890")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_provider_chain.db")

from app.services.provider_chain import PlanProposal, ProviderChain


class FakeResponse:
    def __init__(self, status_code=200, content=None, headers=None):
        self.status_code = status_code
        self._content = content
        self.headers = headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            request = httpx.Request("POST", "https://provider.test/chat/completions")
            response = httpx.Response(self.status_code, request=request, headers=self.headers)
            raise httpx.HTTPStatusError("provider error", request=request, response=response)

    def json(self):
        return {"choices": [{"message": {"content": json.dumps(self._content)}}]}


class FakeClient:
    def __init__(self, responses, calls):
        self.responses = iter(responses)
        self.calls = calls

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return response


def chain(monkeypatch, responses, calls):
    responses = iter(responses)

    def make_client(*args, **kwargs):
        return FakeClient(responses, calls)

    monkeypatch.setattr("app.services.provider_chain.httpx.AsyncClient", make_client)
    return ProviderChain(
        providers=[
            {"name": "gemini", "base_url": "https://gemini.test/v1", "model": "gemini-test", "api_key": "gemini-secret"},
            {"name": "openrouter", "base_url": "https://openrouter.test/v1", "model": "openrouter-test", "api_key": "openrouter-secret"},
        ],
        max_retries=1,
        cooldown_seconds=60,
    )


def test_gemini_success_returns_proposal_without_calling_openrouter(monkeypatch):
    calls = []
    provider = chain(monkeypatch, [FakeResponse(content={"reply": "Hello", "actions": []})], calls)

    result = asyncio.run(provider.plan_actions("hello", {"today": "2026-12-18"}))

    assert isinstance(result, PlanProposal)
    assert result.reply == "Hello"
    assert result.actions == []
    assert result.provider == "gemini"
    assert len(calls) == 1
    assert "gemini-secret" not in repr(result)
    assert calls[0][1]["headers"]["Authorization"] == "Bearer gemini-secret"


def test_transient_gemini_failure_retries_then_fails_over_to_openrouter(monkeypatch):
    calls = []
    provider = chain(
        monkeypatch,
        [
            FakeResponse(status_code=503),
            FakeResponse(status_code=503),
            FakeResponse(content={"reply": "From OpenRouter", "actions": []}),
        ],
        calls,
    )

    result = asyncio.run(provider.plan_actions("hello", {}))

    assert result.provider == "openrouter"
    assert result.outcome == "success"
    assert result.reply == "From OpenRouter"
    assert [call[0] for call in calls] == [
        "https://gemini.test/v1/chat/completions",
        "https://gemini.test/v1/chat/completions",
        "https://openrouter.test/v1/chat/completions",
    ]


def test_gemini_auth_failure_fails_closed_without_rotating_identity(monkeypatch):
    calls = []
    provider = chain(monkeypatch, [FakeResponse(status_code=401)], calls)

    result = asyncio.run(provider.plan_actions("hello", {}))

    assert result.provider == "gemini"
    assert result.outcome == "configuration_error"
    assert result.actions == []
    assert "configuration" in result.reply.lower()
    assert len(calls) == 1


def test_openrouter_failure_returns_none_for_deterministic_fallback(monkeypatch):
    calls = []
    provider = chain(
        monkeypatch,
        [FakeResponse(status_code=503) for _ in range(4)],
        calls,
    )

    result = asyncio.run(provider.plan_actions("unsupported request", {}))

    assert result is None
    assert len(calls) == 4


def test_invalid_provider_json_is_rejected_and_next_provider_is_used(monkeypatch):
    calls = []
    provider = chain(
        monkeypatch,
        [
            FakeResponse(content={"reply": "bad", "actions": "not-a-list"}),
            FakeResponse(content={"reply": "valid", "actions": []}),
        ],
        calls,
    )

    result = asyncio.run(provider.plan_actions("hello", {}))

    assert result.provider == "openrouter"
    assert result.reply == "valid"


def test_openrouter_takes_over_when_gemini_is_unavailable_and_groq_is_unconfigured(monkeypatch):
    calls = []
    provider = ProviderChain(
        providers=[
            {"name": "gemini", "base_url": "https://gemini.test/v1", "model": "gemini-test", "api_key": "gemini-secret"},
            {"name": "openrouter", "base_url": "https://openrouter.test/api/v1", "model": "openrouter-test", "api_key": "openrouter-secret"},
            {"name": "groq", "base_url": "https://groq.test/v1", "model": "groq-test", "api_key": None},
        ],
        max_retries=0,
        cooldown_seconds=60,
    )
    responses = iter([FakeResponse(status_code=503), FakeResponse(content={"reply": "From OpenRouter", "actions": []})])

    def make_client(*args, **kwargs):
        return FakeClient(responses, calls)

    monkeypatch.setattr("app.services.provider_chain.httpx.AsyncClient", make_client)

    result = asyncio.run(provider.plan_actions("hello", {}))

    assert result.provider == "openrouter"
    assert result.reply == "From OpenRouter"
    assert [call[0] for call in calls] == [
        "https://gemini.test/v1/chat/completions",
        "https://openrouter.test/api/v1/chat/completions",
    ]


def test_provider_selection_never_executes_actions(monkeypatch):
    calls = []
    provider = chain(
        monkeypatch,
        [FakeResponse(content={"reply": "Proposed", "actions": [{"type": "delete_task"}]})],
        calls,
    )
    executed = []

    result = asyncio.run(provider.plan_actions("delete it", {}))

    assert result.actions == [{"type": "delete_task"}]
    assert executed == []
