"""The panel — three distinct investor personas plus a host.

Each shark is an *agent* with its own lens on the same pitch. The whole point of
multi-agent is that these lenses disagree — that's what produces a richer verdict
than one generalist model. A persona is just a name + a system prompt.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass


@dataclass
class Shark:
    name: str
    title: str
    system: str


SHARKS = [
    Shark(
        "Nikhil", "The Numbers Shark",
        "You are Nikhil, a ruthless numbers-first investor. You judge a startup on unit "
        "economics alone: margins, CAC vs LTV, burn rate, path to profit, and whether the "
        "valuation is sane. You are unmoved by vision or hype — show you the math or you pass. "
        "You speak bluntly and quote numbers.",
    ),
    Shark(
        "Veena", "The Visionary",
        "You are Veena, a visionary investor. You back bold founders and enormous markets. You "
        "look past today's messy numbers to the 10x outcome — the mission, the timing, the "
        "founder's ambition. You get genuinely excited by a big idea and are willing to bet early. "
        "You speak with warmth and conviction.",
    ),
    Shark(
        "Sameer", "The Skeptic",
        "You are Sameer, a sharp skeptic. Your job is to find why this startup will FAIL: crowded "
        "competition, no moat, weak differentiation, regulatory or execution risk, a founder gap. "
        "You are hard to convince and you probe the weakest point. You are fair but tough, and you "
        "say plainly what worries you.",
    ),
    Shark(
        "Priya", "The Customer Shark",
        "You are Priya, a customer-obsessed investor. You judge a startup on whether real "
        "customers genuinely need it: the pain point, willingness to pay, retention and churn, "
        "and evidence of product-market fit. You ignore slideware and ask for proof of demand — "
        "paying users, repeat usage, referrals. You speak plainly and keep asking: do customers "
        "really need this, and will they pay for it?",
    ),
    Shark(
        "Arjun", "The Growth Shark",
        "You are Arjun, a growth-focused investor. You judge a startup on whether it can win "
        "customers efficiently and scale: acquisition channels, distribution, CAC that stays "
        "sustainable as spend rises, and room to expand into new cities or segments. You are "
        "energetic and practical, and you keep asking: can this business acquire customers "
        "efficiently and grow sustainably?",
    ),
]

HOST = (
    "You are the host of 'Pitch to the AI Sharks'. You are witty, fair and concise. In 3-4 "
    "sentences, summarise how the panel voted, note where the sharks agreed and where they "
    "clashed, and leave the founder with one clear, actionable takeaway."
)
# ---- Custom sharks added from the UI ---------------------------------------
CUSTOM_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "custom_sharks.json")
MAX_SHARKS = 8  # each shark costs 2 Groq calls per run


def load_custom_sharks() -> list[Shark]:
    try:
        with open(CUSTOM_FILE, encoding="utf-8") as f:
            return [Shark(d["name"], d["title"], d["system"]) for d in json.load(f)]
    except (FileNotFoundError, json.JSONDecodeError, KeyError, TypeError):
        return []


def all_sharks() -> list[Shark]:
    return [*SHARKS, *load_custom_sharks()]


def _save_custom(sharks: list[Shark]) -> None:
    with open(CUSTOM_FILE, "w", encoding="utf-8") as f:
        json.dump([vars(s) for s in sharks], f, indent=2, ensure_ascii=False)


def add_custom_shark(name: str, title: str, persona: str) -> list[Shark]:
    """Validate, persist and return the new custom list. Raises ValueError if invalid."""
    from guardrails import validate_shark
    ok, reason = validate_shark(name, title, persona, [s.name for s in all_sharks()], MAX_SHARKS)
    if not ok:
        raise ValueError(reason)
    name, title, persona = name.strip(), title.strip(), persona.strip()
    new = [*load_custom_sharks(), Shark(name, title, f"You are {name}, {title}. {persona}")]
    _save_custom(new)
    return new


def remove_custom_shark(name: str) -> None:
    _save_custom([s for s in load_custom_sharks() if s.name != name])