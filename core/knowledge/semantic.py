"""Search by meaning, with the chosen provider's embeddings. Off unless the user turns it on.

The texts searched are sent to that provider, which is why it is a setting. Claude offers no
embeddings, so with Claude the search stays by words. Vectors are cached on this PC.
"""
from __future__ import annotations

import hashlib
import math

from core import safe_store
from core.paths import USER_DATA_DIR
from core.providers import current_provider
from core.providers.base import ProviderError, post_json
from memory.config_manager import load_api_keys

CACHE_FILE = USER_DATA_DIR / "embeddings.json"
CACHE_SIZE = 2000
BATCH = 64
MAX_CHARS = 2000
GEMINI_MODEL = "gemini-embedding-001"
OPENAI_MODEL = "text-embedding-3-small"
OLLAMA_MODEL = "nomic-embed-text"


def enabled(config: dict) -> bool:
    return bool(config.get("semantic_search"))


def model_for(config: dict) -> str:
    """Which embedding model would be used; "" when the chosen provider has none."""
    name = current_provider(config)
    if name == "gemini":
        return "" if str(config.get("voice_mode") or "").lower() == "offline" else GEMINI_MODEL
    if name == "openai":
        return str(config.get("openai_embed_model") or OPENAI_MODEL)
    if name == "ollama":
        return str(config.get("ollama_embed_model") or OLLAMA_MODEL)
    return ""


def _fetch(config: dict, model: str, texts: list) -> list:
    name = current_provider(config)
    if name == "gemini":
        from core import gemini
        reply = gemini.client(timeout_ms=30000, key=config.get("gemini_api_key", "")).models.embed_content(
            model=model, contents=texts)
        return [list(item.values) for item in reply.embeddings]
    from core.providers import build_provider
    provider = build_provider(config)
    if name == "openai":
        data = post_json(f"{provider.url}/v1/embeddings", {"model": model, "input": texts},
                         {"Authorization": f"Bearer {provider.key}"} if provider.key else {}, timeout=30)
        return [item["embedding"] for item in sorted(data["data"], key=lambda item: item["index"])]
    return post_json(f"{provider.url}/api/embed", {"model": model, "input": texts}, timeout=60)["embeddings"]


def _key(model: str, text: str) -> str:
    return hashlib.sha256(f"{model}\n{text}".encode("utf-8")).hexdigest()[:32]


def embed(texts: list, config: dict | None = None) -> list | None:
    """A vector per text, or None when search by meaning is off, unavailable or failed."""
    config = load_api_keys() if config is None else config
    model = model_for(config) if enabled(config) else ""
    if not model or not texts:
        return None
    texts = [str(text)[:MAX_CHARS] for text in texts]
    try:
        cache = safe_store.read_json(CACHE_FILE, {})
        missing = [t for t in dict.fromkeys(texts) if _key(model, t) not in cache]
        for start in range(0, len(missing), BATCH):
            batch = missing[start:start + BATCH]
            for text, vector in zip(batch, _fetch(config, model, batch), strict=True):
                cache[_key(model, text)] = [round(float(v), 5) for v in vector]
        if missing:
            safe_store.write_json(CACHE_FILE, dict(list(cache.items())[-CACHE_SIZE:]))
        return [cache[_key(model, t)] for t in texts]
    except (ProviderError, OSError, KeyError, TypeError, ValueError, AttributeError) as error:
        print(f"[Knowledge] Search by meaning is unavailable: {error}")
        return None
    except Exception as error:  # the provider's own library may raise anything
        print(f"[Knowledge] Search by meaning failed: {type(error).__name__}")
        return None


def cosine(a: list, b: list) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    size = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / size if size else 0.0


def clear() -> None:
    CACHE_FILE.unlink(missing_ok=True)
