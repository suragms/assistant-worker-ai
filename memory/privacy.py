"""What is too private to keep: passwords, keys, PINs and card numbers."""
import re

from core.app_logging import KEY_SHAPES

_LAST_WORD = {"password": "password", "passcode": "password", "passwd": "password", "pwd": "password",
              "pin": "PIN", "cvv": "card number", "cvc": "card number", "otp": "one-time code",
              "secret": "secret", "token": "key or token", "credential": "password", "credentials": "password"}
_LAST_TWO = {("api", "key"): "key or token", ("private", "key"): "key or token", ("secret", "key"): "key or token",
             ("access", "key"): "key or token", ("recovery", "key"): "key or token",
             ("recovery", "code"): "recovery code", ("backup", "code"): "recovery code",
             ("recovery", "phrase"): "recovery phrase", ("seed", "phrase"): "recovery phrase",
             ("pin", "code"): "PIN", ("pin", "number"): "PIN", ("card", "number"): "card number",
             ("security", "code"): "card number"}
_SAID = (
    (re.compile(r"\b(?:token|secret|api[ _-]?key)\b\s*[:=]\s*[A-Za-z0-9_\-./+]{8,}", re.I), "key or token"),
    (re.compile(r"\b(?:password|passcode|passwd|pwd)\b\s*(?:(?:is|was)\b|[:=]|to\b)\s*\S", re.I), "password"),
    (re.compile(r"\b(?:pin(?:\s+(?:code|number))?|cvv|cvc|otp)\b\s*(?:(?:is|was)\b|[:=])\s*\d{3,}", re.I), "PIN"),
)
_DIGITS = re.compile(r"(?<![\w+])[2-6](?:[ -]?\d){12,18}(?!\w)")


def _is_card(digits: str) -> bool:
    """The check digit every payment card carries (Luhn)."""
    doubled = [int(d) * (2 if i % 2 else 1) for i, d in enumerate(reversed(digits))]
    return sum(d - 9 if d > 9 else d for d in doubled) % 10 == 0


def sensitive(key: str, value: str) -> str:
    """Why this must not be remembered ("password", "PIN", …), or ""."""
    key, value = str(key or ""), str(value or "")
    if not value.strip():
        return ""
    words = re.findall(r"[a-z]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", key).lower())
    if words and words[-1] in _LAST_WORD:
        return _LAST_WORD[words[-1]]
    if tuple(words[-2:]) in _LAST_TWO:
        return _LAST_TWO[tuple(words[-2:])]
    text = f"{key}\n{value}"
    if KEY_SHAPES.search(text):
        return "key or token"
    for pattern, kind in _SAID:
        if pattern.search(text):
            return kind
    if any(_is_card(re.sub(r"\D", "", found)) for found in _DIGITS.findall(text)):
        return "card number"
    return ""
