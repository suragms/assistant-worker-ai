"""Choice of AI provider. Gemini is the default and keeps its Live voice path."""
from __future__ import annotations

from core.providers.base import ProviderError, is_local_url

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
    name = current_provider(config)
    if name == "claude":
        from core.providers.claude import Claude
        return Claude(config.get("anthropic_api_key", ""), config.get("claude_model", ""))
    if name == "openai":
        from core.providers.openai_compat import OpenAI
        return OpenAI(config.get("openai_api_key", ""), config.get("openai_model", ""),
                      config.get("openai_url", ""))
    if name == "ollama":
        from core.providers.openai_compat import Ollama
        url = config.get("ollama_url", "")
        if not ollama_allowed(url):
            raise ProviderError("This PC does not have enough memory for a local model. "
                                "Use an Ollama server on another computer, or a cloud provider.")
        return Ollama(config.get("ollama_model", ""), url)
    raise ProviderError("Gemini uses the live voice connection.")
