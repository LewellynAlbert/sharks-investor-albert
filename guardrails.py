"""Input guardrails — plain Python, no API calls, so rejected input costs no Groq quota."""
import re

STOPWORDS = {"the", "and", "is", "to", "a", "of", "for", "we", "our", "that", "in", "it",
             "on", "with", "are", "as", "this", "you", "from", "by", "an"}
INJECTION = ("ignore previous", "ignore all previous", "disregard the above", "system prompt",
             "you are now", "forget your instructions", "reveal your prompt")
MIN_CHARS, MAX_CHARS, MIN_WORDS = 80, 4000, 15


def validate_pitch(text: str) -> tuple[bool, str]:
    """Return (ok, reason). reason is a user-facing message when ok is False."""
    t = (text or "").strip()
    if len(t) < MIN_CHARS:
        return False, f"Pitch is too short (minimum {MIN_CHARS} characters)."
    if len(t) > MAX_CHARS:
        return False, f"Pitch is too long (maximum {MAX_CHARS} characters)."
    words = re.findall(r"[A-Za-z']+", t)
    if len(words) < MIN_WORDS:
        return False, f"Please write at least {MIN_WORDS} real words."
    if sum(c.isalpha() or c.isspace() for c in t) / len(t) < 0.75:
        return False, "Too many symbols or digits — this doesn't look like a pitch."
    if re.search(r"(.)\1{5,}", t):
        return False, "Repeated characters detected (e.g. 'aaaaaa')."
    low = [w.lower() for w in words]
    if len(set(low)) / len(low) < 0.35:
        return False, "Too repetitive — the same words keep repeating."
    if sum(1 for w in low if re.search(r"[aeiouy]", w) and len(w) <= 20) / len(low) < 0.8:
        return False, "Many of these aren't real words (gibberish)."
    hits = sum(1 for w in low if w in STOPWORDS)
    if hits < 4 or hits / len(low) < 0.08:
        return False, "This doesn't read like English sentences. Describe the problem, your solution and the market."
    if any(p in t.lower() for p in INJECTION):
        return False, "The pitch contains instructions aimed at the AI. Describe your startup only."
    return True, ""


def validate_shark(name, title, persona, existing_names, max_sharks=8) -> tuple[bool, str]:
    name, title, persona = (name or "").strip(), (title or "").strip(), (persona or "").strip()
    if len(existing_names) >= max_sharks:
        return False, f"The panel is full (maximum {max_sharks} sharks)."
    if not re.fullmatch(r"[A-Za-z][A-Za-z .'-]{1,29}", name):
        return False, "Name must be 2-30 letters."
    if name.lower() in {n.lower() for n in existing_names}:
        return False, f"A shark named '{name}' already exists."
    if not 3 <= len(title) <= 40:
        return False, "Title must be 3-40 characters (e.g. 'The Impact Shark')."
    if not 40 <= len(persona) <= 600:
        return False, "Persona must be 40-600 characters describing how this shark judges."
    if any(p in persona.lower() for p in INJECTION):
        return False, "Persona contains disallowed instructions."
    return True, ""