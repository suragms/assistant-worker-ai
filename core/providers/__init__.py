"""Choice of AI provider. Gemini is the default and keeps its Live voice path."""
from __future__ import annotations

from urllib.parse import urlparse

from core.providers.base import ProviderError, is_local_url, reply_seconds

NAMES = {"gemini": "Google Gemini (live voice)", "openai": "OpenAI or compatible",
         "claude": "Anthropic Claude", "ollama": "Ollama (local or your own server)"}


def current_provider(config: dict) -> str:
    name = str(config.get("ai_provider") or "gemini").lower()
    return name if name in NAMES else "gemini"


def ollama_allowed(url: str) -> bool:
    """A local model does not fit next to the app on a 4 GB PC."""
    if url and not is_local_url(url):
        return True
    from core.resource_governor import PerformanceMode, get_resource_governor
    return get_resource_governor().hardware_tier != PerformanceMode.ECO


def build_provider(config: dict):
    name, timeout = current_provider(config), reply_seconds(config)
    if name == "claude":
        from core.providers.claude import Claude
        return Claude(config.get("anthropic_api_key", ""), config.get("claude_model", ""), timeout)
    if name == "openai":
        from core.providers.openai_compat import OpenAI
        return OpenAI(config.get("openai_api_key", ""), config.get("openai_model", ""),
                      config.get("openai_url", ""), timeout)
    if name == "ollama":
        from core.providers.openai_compat import Ollama
        url = config.get("ollama_url", "")
        if not ollama_allowed(url):
            raise ProviderError("This PC does not have enough memory for a local model. "
                                "Use an Ollama server on another computer, or a cloud provider.", "setup")
        return Ollama(config.get("ollama_model", ""), url, timeout)
    raise ProviderError("Gemini uses the live voice connection.", "setup")


def describe(config: dict) -> tuple[str, str]:
    """Who answers: a word for the header and a sentence about it. Never contains a key."""
    name, change = current_provider(config), " Click to change."
    if name == "gemini":
        if str(config.get("voice_mode") or "").lower() == "offline":
            return "This PC", "Offline voice: simple commands run on this PC and nothing is sent." + change
        from core.gemini import live_model
        return "Gemini", f"Gemini Live answers, with the model {live_model().split('/')[-1]}." + change
    if name == "claude":
        from core.providers.claude import DEFAULT_MODEL
        return "Claude", f"{config.get('claude_model') or DEFAULT_MODEL} answers, through api.anthropic.com." + change
    from core.providers.openai_compat import OLLAMA_URL, OPENAI_URL
    ollama = name == "ollama"
    url = str(config.get(f"{name}_url") or (OLLAMA_URL if ollama else OPENAI_URL))
    model, host = config.get(f"{name}_model") or "No model chosen yet", urlparse(url).hostname or url
    where = "on this PC" if is_local_url(url) else f"at {host}"
    short = ("Ollama" if ollama else "Local server" if is_local_url(url)
             else "OpenAI" if host == "api.openai.com" else "Own server")
    return short, f"{model} answers, {where}." + change
