"""The multi-agent panel, as a LangGraph graph.

Three stages, each a node:
  panel  → every shark judges the pitch independently   (round 1)
  debate → every shark re-judges after seeing the others (they react)
  host   → the host synthesises the final verdicts

Sharks return STRUCTURED verdicts via Groq's native structured outputs
(method="json_schema", strict=True). The host writes a free-text wrap-up.
Needs a free Groq API key as GROQ_API_KEY (see .env.example).
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import List, TypedDict

from dotenv import load_dotenv, find_dotenv
import groq
from langchain_groq import ChatGroq
from langgraph.graph import StateGraph, END

import cerebras_client
from schema import Verdict
from sharks import SHARKS, HOST

load_dotenv(find_dotenv(usecwd=True))

# The same model as Weeks 1, 2 and 4 — one model across the whole course.
MODEL = os.getenv("GROQ_MODEL") or "openai/gpt-oss-120b"  # empty or unset -> default


# Fallback chain. If a backend's quota is used up (HTTP 429) the app moves to the next one:
#   1. Groq with GROQ_MODEL   2. Cerebras gpt-oss-120b (only if CEREBRAS_API_KEY is set,
#   a separate account with a separate quota)   3. Groq gpt-oss-120b (its own Groq quota).
GROQ_FALLBACK_MODEL = "openai/gpt-oss-120b"
COOLDOWN_SECONDS = 600  # skip a rate-limited backend for 10 min instead of re-hitting it
_cooldown_until: dict[tuple[str, str], float] = {}
RATE_LIMIT_ERRORS = (groq.RateLimitError, cerebras_client.CerebrasRateLimitError)


def _backends() -> list[tuple[str, str]]:
    """Ordered, de-duplicated (provider, model) pairs. Evaluated per call so a secret
    added later is picked up without a code change."""
    chain = [("groq", MODEL)]
    if cerebras_client.is_configured():
        chain.append(("cerebras", cerebras_client.MODEL))
    chain.append(("groq", GROQ_FALLBACK_MODEL))
    return list(dict.fromkeys(chain))


class QuotaExhaustedError(Exception):
    """Every backend is rate-limited. The message is safe to show to users."""


def _retry_hint(err: Exception) -> str:
    m = re.search(r"try again in ([0-9hms.]+)", str(err))
    return f" Please try again in about {m.group(1)}." if m else " Please try again later."


# max_retries: the Groq SDK honours retry-after for short waits (per-minute limits), so a
# few retries ride those out. A daily-quota 429 has a retry-after of many minutes; the SDK
# raises it straight away and _with_fallback moves on to the next model.
def _llm(temperature: float = 0.4, model: str | None = None) -> ChatGroq:
    # reasoning_effort="low" + a generous max_tokens: gpt-oss spends tokens "thinking" before
    # it writes the JSON; if they run out, Groq returns json_validate_failed with an
    # EMPTY failed_generation.
    return ChatGroq(model=model or MODEL, temperature=temperature, max_retries=4,
                    reasoning_effort="low", max_tokens=2048)


def _with_fallback(call):
    """Run call(provider, model) on each backend in turn, skipping rate-limited ones."""
    last_err = None
    for backend in _backends():
        if _cooldown_until.get(backend, 0) > time.time():
            continue
        try:
            return call(*backend)
        except RATE_LIMIT_ERRORS as err:
            _cooldown_until[backend] = time.time() + COOLDOWN_SECONDS
            last_err = err
        except cerebras_client.CerebrasError:
            # Cerebras is only a fallback: a broken/misconfigured key must not mask the
            # real (Groq) error, so just move on to the next backend.
            _cooldown_until[backend] = time.time() + COOLDOWN_SECONDS
    hint = _retry_hint(last_err) if last_err else " Please try again later."
    raise QuotaExhaustedError("The AI service's daily request limit has been reached." + hint) from last_err


class State(TypedDict):
    pitch: str
    round1: List[Verdict]
    final: List[Verdict]
    summary: str


def _format(verdicts: List[Verdict]) -> str:
    lines = []
    for v in verdicts:
        offer = f"  Offer: {v.offer}" if v.offer else ""
        lines.append(f"- {v.shark} — {v.stance}: {v.reasoning}{offer}")
    return "\n".join(lines)


STRUCTURED_ATTEMPTS = 3


def _recover_verdict(err: groq.BadRequestError):
    """gpt-oss sometimes emits a complete Verdict plus a stray character (e.g. an extra
    '}'), which Groq rejects as json_validate_failed. The rejected text comes back in
    the error as failed_generation, so parse the first JSON object out of it."""
    body = err.body if isinstance(err.body, dict) else {}
    text = (body.get("error", body) or {}).get("failed_generation") or ""
    start = text.find("{")
    if start < 0:
        return None
    try:
        obj, _ = json.JSONDecoder().raw_decode(text[start:])
        return Verdict.model_validate(obj)
    except (ValueError, TypeError):
        return None


def _invoke_verdict(prompt: str) -> Verdict:
    """Call the model for a structured Verdict. On the intermittent Groq json_validate_failed
    400, first try to recover the verdict from the rejected text, then retry. A 429 moves on
    to the next backend (see _with_fallback)."""
    def call(provider: str, model: str) -> Verdict:
        if provider == "cerebras":
            return cerebras_client.verdict(prompt)
        chain = _llm(model=model).with_structured_output(Verdict, method="json_schema", strict=True)
        for attempt in range(1, STRUCTURED_ATTEMPTS + 1):
            try:
                return chain.invoke(prompt)
            except groq.BadRequestError as err:
                recovered = _recover_verdict(err)
                if recovered is not None:
                    return recovered
                if attempt == STRUCTURED_ATTEMPTS:
                    raise
                time.sleep(attempt)  # brief backoff: 1s, 2s
    return _with_fallback(call)


def _evaluate(shark, pitch: str, others: str = "") -> Verdict:
    prompt = (
        shark.system
        + "\n\nYou are judging this startup pitch:\n\"\"\"\n" + pitch + "\n\"\"\"\n"
    )
    if others:
        prompt += ("\nThe other sharks have given their takes:\n" + others
                   + "\n\nReact to them where you disagree, then give YOUR verdict.\n")
    prompt += (f"\nRespond as {shark.name}. Decide INVEST or PASS, make an offer only if you "
               "invest, and give your reasoning in your own voice.")
    # method="json_schema" + strict=True = Groq's native structured outputs with
    # constrained decoding, so a Verdict cannot come back malformed. Drop either
    # argument and this panel's 6 calls per run start failing intermittently
    # (tool_use_failed without the method, json_validate_failed without strict).
    # Strict mode only exists on openai/gpt-oss-* models.
    verdict = _invoke_verdict(prompt)
    verdict.shark = shark.name  # enforce correct attribution
    return verdict


def _host(state: State) -> dict:
    prompt = (HOST + "\n\nThe pitch:\n" + state["pitch"]
              + "\n\nThe panel's final verdicts:\n" + _format(state["final"])
              + "\n\nGive your wrap-up.")
    def call(provider: str, model: str) -> str:
        if provider == "cerebras":
            return cerebras_client.text(prompt)
        return _llm(0.5, model).invoke(prompt).content
    return {"summary": _with_fallback(call)}


def build_panel(sharks=None):
    sharks = list(sharks or SHARKS)

    def _panel(state: State) -> dict:
        return {"round1": [_evaluate(s, state["pitch"]) for s in sharks]}

    def _debate(state: State) -> dict:
        # Each shark reacts to the OTHER sharks' round-1 takes, never its own.
        return {"final": [
            _evaluate(s, state["pitch"], _format([v for v in state["round1"] if v.shark != s.name]))
            for s in sharks
        ]}

    g = StateGraph(State)
    g.add_node("panel", _panel)
    g.add_node("debate", _debate)
    g.add_node("host", _host)
    g.set_entry_point("panel")
    g.add_edge("panel", "debate")
    g.add_edge("debate", "host")
    g.add_edge("host", END)
    return g.compile()


def run_panel(pitch: str, sharks=None) -> dict:
    """Run the full panel and return {'final': [Verdict...], 'summary': str, ...}."""
    return build_panel(sharks).invoke({"pitch": pitch})
