"""Which language the assistant listens for, answers in and speaks with.

The app's own words follow `core.i18n`; these are the choices for the conversation, which can differ.
Each is "app" (the same as the interface), "auto" (whatever the user used), "en" or "ml".
"""
from __future__ import annotations

from core import i18n, safe_store

REPLY, LISTEN, SPEAK = "reply_language", "voice_input_language", "voice_output_language"
CHOICES = ("app", "auto", "en", "ml")
DEFAULTS = {REPLY: "app", LISTEN: "auto", SPEAK: "app"}
# Microsoft's online voices, used for samples and for speaking when Gemini is not the voice.
EDGE_VOICES = {"en": ("en-US-AriaNeural", "en-US-GuyNeural"), "ml": ("ml-IN-SobhanaNeural", "ml-IN-MidhunNeural")}
MALAYALAM = ("\u0d00", "\u0d7f")


def choice(key: str) -> str:
    value = safe_store.read_json(i18n.SETTINGS, {}).get(key, DEFAULTS[key])
    return value if value in CHOICES else DEFAULTS[key]


def save(key: str, value: str) -> None:
    if key not in DEFAULTS or value not in CHOICES:
        raise ValueError(f"Unsupported language choice: {key}={value}")
    safe_store.update_json(i18n.SETTINGS, lambda config: config.update({key: value}))


def has_malayalam(text: str) -> bool:
    return any(MALAYALAM[0] <= c <= MALAYALAM[1] for c in text or "")


def resolved(key: str, said: str = "") -> str:
    """"en", "ml" or "auto". `said` is what the user just wrote, which "auto" follows."""
    value = choice(key)
    if value == "app":
        return i18n.language()
    if value == "auto" and said:
        return "ml" if has_malayalam(said) else "en"
    return value


def directive() -> str:
    """What the model is told about language, for its system instructions."""
    wanted = choice(REPLY)
    if wanted == "app":
        wanted = i18n.language()
    rules = ["The user may speak or write English, Malayalam, or both mixed in one sentence; "
             "understand all three and act on the request itself, using your tools as usual.",
             "Keep file names, code, commands, product names and technical terms (GitHub, repository, API, "
             "Python) exactly as they are; do not translate or transliterate them."]
    if wanted == "ml":
        rules.append("Reply in natural Malayalam, written in Malayalam script (മലയാളം), unless the user asks "
                     "for another language.")
    elif wanted == "en":
        rules.append("Reply in English unless the user asks for another language.")
    else:
        rules.append("Reply in the language the user used in their last message.")
    heard = resolved(LISTEN)
    if heard == "ml":
        rules.append("Expect spoken Malayalam. Write what you hear in Malayalam script, never as English words "
                     "that only sound similar. If you cannot make it out, say so and ask again.")
    return "[LANGUAGE]\n" + "\n".join(f"- {rule}" for rule in rules)
