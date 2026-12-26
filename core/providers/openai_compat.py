"""OpenAI (and compatible servers) and Ollama, over plain HTTP."""
from __future__ import annotations

import base64
import json
import uuid

from core.providers import usage
from core.providers.base import (REPLY_SECONDS, ProviderError, Reply, ToolCall, is_local_url,
                                 parameters_of, post_json, stream_json)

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

    def _streamed(self, url: str, body: dict, headers: dict, on_text) -> dict:
        """The pieces of a streamed reply, put together in the form of an unstreamed one."""
        words, calls, finish = [], {}, None
        for event in stream_json(url, {**body, "stream": True}, headers, timeout=self.timeout):
            if event.get("error"):
                raise ProviderError("The server reported an error part way through; nothing was run.")
            choice = (event.get("choices") or [{}])[0]
            delta = choice.get("delta") or {}
            if delta.get("content"):
                words.append(delta["content"])
                on_text(delta["content"])
            for part in delta.get("tool_calls") or []:
                call = calls.setdefault(part.get("index", 0), {"id": "", "type": "function",
                                                               "function": {"name": "", "arguments": ""}})
                call["id"] = part.get("id") or call["id"]
                function = part.get("function") or {}
                call["function"]["name"] += function.get("name") or ""
                call["function"]["arguments"] += function.get("arguments") or ""
            finish = choice.get("finish_reason") or finish
        if not finish:
            raise ProviderError("The reply was cut off before it finished; nothing was run.")
        message = {"content": "".join(words) or None, "tool_calls": [calls[i] for i in sorted(calls)]}
        return {"choices": [{"message": message, "finish_reason": finish}]}

    def complete(self, system: str, messages: list, tools: list, on_text=None) -> Reply:
        url = f"{self.url}/v1/chat/completions"
        body = {"model": self.model, **({"tools": _functions(tools)} if tools else {}),
                "messages": [{"role": "system", "content": system}, *messages]}
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        data = self._streamed(url, body, headers, on_text) if on_text \
            else post_json(url, body, headers, timeout=self.timeout)
        usage.record("openai", data.get("usage"))  # a streamed reply carries no count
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

    def can_see(self) -> bool:
        """False only when the server lists what the model can do and pictures are not in it."""
        try:
            listed = post_json(f"{self.url}/api/show", {"model": self.model}, timeout=15).get("capabilities")
        except ProviderError:
            return True  # the request itself will say what is wrong
        return not listed or "vision" in listed

    def user_message(self, text: str, image: bytes | None) -> dict:
        message = {"role": "user", "content": text}
        if image and not self.can_see():
            raise ProviderError(f"{self.model} cannot look at pictures. Choose a vision model, or turn live "
                                "screen pictures off.", "model")
        if image:
            message["images"] = [base64.standard_b64encode(image).decode("ascii")]
        return message

    def _streamed(self, url: str, body: dict, on_text) -> dict:
        words, calls, done, counts = [], [], False, {}
        for event in stream_json(url, {**body, "stream": True}, timeout=self.timeout):
            if event.get("error"):
                raise ProviderError("Ollama reported an error part way through; nothing was run.")
            piece = event.get("message") or {}
            if piece.get("content"):
                words.append(piece["content"])
                on_text(piece["content"])
            calls += piece.get("tool_calls") or []
            done = done or bool(event.get("done"))
            counts.update({n: event[n] for n in ("prompt_eval_count", "eval_count") if n in event})
        if not done:
            raise ProviderError("The reply was cut off before it finished; nothing was run.")
        message = {"role": "assistant", "content": "".join(words)}
        return {"message": {**message, **({"tool_calls": calls} if calls else {})}, **counts}

    def complete(self, system: str, messages: list, tools: list, on_text=None) -> Reply:
        url = f"{self.url}/api/chat"
        body = {"model": self.model, "stream": False, **({"tools": _functions(tools)} if tools else {}),
                "messages": [{"role": "system", "content": system}, *messages]}
        data = self._streamed(url, body, on_text) if on_text else post_json(url, body, timeout=self.timeout)
        usage.record("ollama", data)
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
