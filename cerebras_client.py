"""Minimal Cerebras Inference client, used as a fallback when Groq is rate-limited.

Cerebras exposes an OpenAI-compatible chat API, so plain httpx is enough (httpx is
already installed as a dependency of groq) — no extra SDK to install or pin.
Docs: https://inference-docs.cerebras.ai/capabilities/structured-outputs
"""
from __future__ import annotations

import json
import os

import httpx

from schema import Verdict

URL = "https://api.cerebras.ai/v1/chat/completions"
MODEL = "gpt-oss-120b"
TIMEOUT_SECONDS = 60

# Strict mode needs additionalProperties:false on every object; the optional offer is a
# non-root anyOf union with null (both are supported by Cerebras strict mode).
VERDICT_SCHEMA = {
    "type": "object",
    "properties": {
        "shark": {"type": "string"},
        "stance": {"type": "string"},
        "offer": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "reasoning": {"type": "string"},
    },
    "required": ["shark", "stance", "offer", "reasoning"],
    "additionalProperties": False,
}


class CerebrasRateLimitError(Exception):
    """HTTP 429 from Cerebras. str() contains the provider message (incl. retry hint)."""


class CerebrasError(Exception):
    """Any other failure talking to Cerebras."""


def is_configured() -> bool:
    return bool(os.getenv("CEREBRAS_API_KEY"))


def _post(payload: dict) -> str:
    key = os.getenv("CEREBRAS_API_KEY")
    if not key:
        raise CerebrasError("CEREBRAS_API_KEY is not set")
    try:
        resp = httpx.post(URL, json=payload, timeout=TIMEOUT_SECONDS,
                          headers={"Authorization": f"Bearer {key}"})
    except httpx.HTTPError as e:
        raise CerebrasError(f"Cerebras request failed: {type(e).__name__}") from e
    if resp.status_code == 429:
        raise CerebrasRateLimitError(resp.text[:300])
    if resp.status_code >= 400:
        raise CerebrasError(f"Cerebras error {resp.status_code}: {resp.text[:300]}")
    try:
        return resp.json()["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, ValueError) as e:
        raise CerebrasError("Unexpected Cerebras response shape") from e


def _payload(prompt: str, temperature: float, **extra) -> dict:
    return {"model": MODEL, "temperature": temperature, "reasoning_effort": "low",
            "max_completion_tokens": 2048,
            "messages": [{"role": "user", "content": prompt}], **extra}


def verdict(prompt: str, temperature: float = 0.4) -> Verdict:
    content = _post(_payload(prompt, temperature, response_format={
        "type": "json_schema",
        "json_schema": {"name": "verdict", "strict": True, "schema": VERDICT_SCHEMA}}))
    try:
        obj, _ = json.JSONDecoder().raw_decode(content.strip())
        return Verdict.model_validate(obj)
    except (ValueError, TypeError) as e:
        raise CerebrasError("Cerebras returned an invalid verdict") from e


def text(prompt: str, temperature: float = 0.5) -> str:
    return _post(_payload(prompt, temperature))
