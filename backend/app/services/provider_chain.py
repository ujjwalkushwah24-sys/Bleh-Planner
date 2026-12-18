"""Compliant Gemini -> OpenRouter -> optional Groq failover."""
from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import time
from typing import Any

import httpx

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class PlanProposal:
    reply: str
    actions: list[dict[str, Any]]
    provider: str
    model: str
    latency_ms: float
    outcome: str


class ProviderChain:
    def __init__(self, providers: list[dict[str, Any]], max_retries: int = 1, cooldown_seconds: float = 30.0):
        self.providers = providers
        self.max_retries = max(0, max_retries)
        self.cooldown_seconds = max(0.0, cooldown_seconds)
        self._cooldowns: dict[str, float] = {}

    def _available(self, provider: dict[str, Any], now: float) -> bool:
        return self._cooldowns.get(provider["name"], 0.0) <= now

    def _cooldown(self, provider: dict[str, Any], now: float) -> None:
        self._cooldowns[provider["name"]] = now + self.cooldown_seconds

    @staticmethod
    def _proposal(provider: dict[str, Any], parsed: Any, latency_ms: float, outcome: str) -> PlanProposal | None:
        if not isinstance(parsed, dict) or not isinstance(parsed.get("reply"), str):
            return None
        actions = parsed.get("actions", [])
        if not isinstance(actions, list) or not all(isinstance(action, dict) for action in actions):
            return None
        return PlanProposal(
            reply=parsed["reply"],
            actions=actions,
            provider=provider["name"],
            model=provider["model"],
            latency_ms=latency_ms,
            outcome=outcome,
        )

    async def plan_actions(self, message: str, context: dict) -> PlanProposal | None:
        if not self.providers:
            return None
        payload = {
            "messages": [
                {"role": "system", "content": context.get("system_prompt", "")},
                {"role": "user", "content": json.dumps({"context": context, "message": message})},
            ],
            "temperature": 0.4,
            "response_format": {"type": "json_object"},
        }
        now = time.monotonic()
        for provider in self.providers:
            if not provider.get("api_key") or not provider.get("base_url") or not self._available(provider, now):
                continue
            attempts = self.max_retries + 1
            for attempt in range(attempts):
                started = time.perf_counter()
                try:
                    request_payload = {**payload, "model": provider["model"]}
                    async with httpx.AsyncClient(timeout=provider.get("timeout", 60.0)) as client:
                        response = await client.post(
                            f'{provider["base_url"].rstrip("/")}/chat/completions',
                            json=request_payload,
                            headers={"Authorization": f'Bearer {provider["api_key"]}'},
                        )
                    latency_ms = (time.perf_counter() - started) * 1000
                    if response.status_code in (401, 403):
                        log.error("provider=%s outcome=configuration_error", provider["name"])
                        return PlanProposal(
                            reply="AI configuration needs operator attention. Nothing was changed.",
                            actions=[], provider=provider["name"], model=provider["model"],
                            latency_ms=latency_ms, outcome="configuration_error",
                        )
                    if response.status_code == 429 or response.status_code >= 500:
                        self._cooldown(provider, time.monotonic())
                        if attempt + 1 < attempts:
                            continue
                        break
                    if response.status_code >= 400:
                        log.warning("provider=%s outcome=request_error status=%s", provider["name"], response.status_code)
                        break
                    try:
                        content = response.json()["choices"][0]["message"]["content"]
                        parsed = json.loads(content)
                    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                        log.warning("provider=%s outcome=invalid_schema", provider["name"])
                        break
                    proposal = self._proposal(provider, parsed, latency_ms, "success")
                    if proposal is not None:
                        return proposal
                    log.warning("provider=%s outcome=invalid_schema", provider["name"])
                    break
                except (httpx.TimeoutException, httpx.NetworkError) as exc:
                    self._cooldown(provider, time.monotonic())
                    log.warning("provider=%s outcome=transient_error type=%s", provider["name"], type(exc).__name__)
                    if attempt + 1 >= attempts:
                        break
                except Exception as exc:
                    log.warning("provider=%s outcome=provider_error type=%s", provider["name"], type(exc).__name__)
                    break
        return None
