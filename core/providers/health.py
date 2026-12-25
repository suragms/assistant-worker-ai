"""Whether the chosen AI can be used: is the key accepted, is the model there.

Only lists of models are read. That costs nothing and sends nothing said or seen.
"""
from __future__ import annotations

from urllib.parse import quote

from core.providers import build_provider, current_provider
from core.providers.base import ProviderError, get_json, post_json

GEMINI_MODELS = "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000"
SECONDS = 15


def check(config: dict) -> tuple[bool, str]:
    """(it works, what to tell the user). Never raises."""
    try:
        name = current_provider(config)
        if name == "gemini":
            return _gemini(config)
        return {"claude": _claude, "openai": _openai, "ollama": _ollama}[name](build_provider(config))
    except ProviderError as error:
        return False, str(error)
    except (AttributeError, TypeError, ValueError):
        return False, "The server's answer could not be understood. Check the server address."


def _gemini(config):
    key = config.get("gemini_api_key")
    if not key:
        return False, "Add your Gemini API key first."
    listed = {model.get("name") for model in
              get_json(GEMINI_MODELS, {"x-goog-api-key": key}, SECONDS).get("models", [])}
    from core.gemini import LIVE_MODELS
    voice = " Its live voice model is available." if listed.intersection(LIVE_MODELS) else ""
    return True, f"Gemini accepted the key.{voice}"


def _claude(provider):
    from core.providers.claude import MODELS_URL
    get_json(f"{MODELS_URL}/{quote(provider.model, safe='')}", provider.headers(), SECONDS)
    return True, f"Claude accepted the key and {provider.model} is available."


def _openai(provider):
    headers = {"Authorization": f"Bearer {provider.key}"} if provider.key else {}
    listed = [model.get("id") for model in get_json(f"{provider.url}/v1/models", headers, SECONDS).get("data") or []]
    if provider.model in listed:
        return True, f"Connected. {provider.model} is available."
    return False, f"Connected, but the server does not list a model called {provider.model}."


def _ollama(provider):
    listed = {model.get("name") for model in
              get_json(f"{provider.url}/api/tags", timeout=SECONDS).get("models") or []}
    if not {provider.model, f"{provider.model}:latest"} & listed:
        return False, (f"Ollama is running, but has no model called {provider.model}. "
                       f"Get it with: ollama pull {provider.model}")
    can = post_json(f"{provider.url}/api/show", {"model": provider.model}, timeout=SECONDS).get("capabilities")
    if can is not None and "tools" not in can:
        return False, f"{provider.model} can chat but cannot use tools, so it cannot act on this PC."
    return True, f"Connected. {provider.model} is available."
