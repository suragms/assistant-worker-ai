"""OpenAI (and compatible servers) and Ollama, over plain HTTP."""
from __future__ import annotations

import base64
import json
import uuid

from core.providers.base import (REPLY_SECONDS, ProviderError, Reply, ToolCall, is_local_url,
                                 parameters_of, post_json)

OPENAI_URL = "https://api.openai.com"
OLLAMA_URL = "http://localhost:11434"


def _functions(tools: list) -> list:
    return [{"type": "function", "function": {
        "name": t["name"], "description": t.get("description", ""),
        "parameters": parameters_of(t)}} for t in tools]


def _arguments(raw):
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


class OpenAI:
    def __init__(self, key: str, model: str, url: str = "", timeout: float = REPLY_SECONDS):
        self.url = (url or OPENAI_URL).rstrip("/").removesuffix("/v1")
        local = is_local_url(self.url)
        if not key and not local:
            raise ProviderError("Add your OpenAI API key in Settings → AI provider.", "setup")
        if not self.url.startswith("https://") and not local:
            raise ProviderError("The server address must start with https:// so your key is not sent in the clear.",
                                "setup")
        if not model:
            raise ProviderError("Enter the model name in Settings → AI provider.", "setup")
        self.key, self.model, self.timeout = key, model, timeout

    def user_message(self, text: str, image: bytes | None) -> dict:
        if not image:
            return {"role": "user", "content": text}
        data = base64.standard_b64encode(image).decode("ascii")
        return {"role": "user", "content": [
            {"type": "text", "text": text},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{data}"}}]}

    def complete(self, system: str, messages: list, tools: list) -> Reply:
        data = post_json(f"{self.url}/v1/chat/completions",
                         {"model": self.model, **({"tools": _functions(tools)} if tools else {}),
                          "messages": [{"role": "system", "content": system}, *messages]},
                         {"Authorization": f"Bearer {self.key}"} if self.key else {}, timeout=self.timeout)
        try:
            choice = data["choices"][0]
            message = choice["message"]
        except (KeyError, IndexError, TypeError):
            raise ProviderError("The server's reply had no message.") from None
        if choice.get("finish_reason") in ("length", "content_filter"):
            raise ProviderError("The reply was cut off before it finished; nothing was run.")
        calls = message.get("tool_calls") or []
        turn = {"role": "assistant", "content": message.get("content")}
        if calls:
            turn["tool_calls"] = calls
        messages.append(turn)
        return Reply((message.get("content") or "").strip(),
                     [ToolCall(c["id"], c["function"]["name"], _arguments(c["function"].get("arguments")))
                      for c in calls])

    def add_results(self, messages: list, results: list) -> None:
        for call, text, _ in results:
            messages.append({"role": "tool", "tool_call_id": call.id, "content": text})


class Ollama:
    def __init__(self, model: str, url: str = "", timeout: float = REPLY_SECONDS):
        self.url = (url or OLLAMA_URL).rstrip("/")
        if not model:
            raise ProviderError("Enter the Ollama model name in Settings → AI provider.", "setup")
        self.model, self.timeout = model, timeout

    def user_message(self, text: str, image: bytes | None) -> dict:
        message = {"role": "user", "content": text}
        if image:
            message["images"] = [base64.standard_b64encode(image).decode("ascii")]
        return message

    def complete(self, system: str, messages: list, tools: list) -> Reply:
        data = post_json(f"{self.url}/api/chat",
                         {"model": self.model, "stream": False,
                          **({"tools": _functions(tools)} if tools else {}),
                          "messages": [{"role": "system", "content": system}, *messages]},
                         timeout=self.timeout)
        message = data.get("message")
        if not isinstance(message, dict):
            raise ProviderError("Ollama's reply had no message.")
        messages.append(message)
        calls = [ToolCall(uuid.uuid4().hex, c["function"]["name"], _arguments(c["function"].get("arguments")))
                 for c in message.get("tool_calls") or []]
        return Reply((message.get("content") or "").strip(), calls)

    def add_results(self, messages: list, results: list) -> None:
        for call, text, _ in results:
            messages.append({"role": "tool", "tool_name": call.name, "content": text})
