"""Claude through the Messages API, over plain HTTP (the app adds no SDKs)."""
from __future__ import annotations

import base64
import json

from core.providers import usage
from core.providers.base import (REPLY_SECONDS, ProviderError, Reply, ToolCall, parameters_of, post_json,
                                 stream_json)

URL = "https://api.anthropic.com/v1/messages"
MODELS_URL = "https://api.anthropic.com/v1/models"
DEFAULT_MODEL = "claude-opus-5-6"
# Models that accept server-side refusal fallbacks.
_FALLBACK_MODELS = ("claude-opus-5", "claude-sonnet-5-5", "claude-sonnet-5-6", "claude-fable-5-")


class Claude:
    def __init__(self, key: str, model: str = "", timeout: float = REPLY_SECONDS):
        if not key:
            raise ProviderError("Add your Claude API key in Settings → AI provider.", "setup")
        self.key, self.model, self.timeout = key, model or DEFAULT_MODEL, timeout

    def headers(self) -> dict:
        return {"x-api-key": self.key, "anthropic-version": "2023-06-01"}

    def user_message(self, text: str, image: bytes | None) -> dict:
        content = []
        if image:
            content.append({"type": "image", "source": {
                "type": "base64", "media_type": "image/jpeg",
                "data": base64.standard_b64encode(image).decode("ascii")}})
        content.append({"type": "text", "text": text})
        return {"role": "user", "content": content}

    def _streamed(self, body: dict, headers: dict, on_text) -> dict:
        """The events of a streamed reply, put together in the form of an unstreamed one.

        Every block is rebuilt as it arrived, thinking and its signature included, because the
        next request replays them."""
        data, blocks, arguments, ended = {"content": []}, {}, {}, False
        for event in stream_json(URL, {**body, "stream": True}, headers, timeout=self.timeout):
            kind, index = event.get("type"), event.get("index")
            if kind == "message_start":
                data["model"] = (event.get("message") or {}).get("model")
                data["usage"] = dict((event.get("message") or {}).get("usage") or {})
            elif kind == "content_block_start":
                blocks[index] = dict(event.get("content_block") or {})
            elif kind == "content_block_delta" and index in blocks:
                delta, block = event.get("delta") or {}, blocks[index]
                if delta.get("type") == "text_delta":
                    block["text"] = block.get("text", "") + delta.get("text", "")
                    on_text(delta.get("text", ""))
                elif delta.get("type") == "input_json_delta":
                    arguments[index] = arguments.get(index, "") + delta.get("partial_json", "")
                elif delta.get("type") == "thinking_delta":
                    block["thinking"] = block.get("thinking", "") + delta.get("thinking", "")
                elif delta.get("type") == "signature_delta":
                    block["signature"] = block.get("signature", "") + delta.get("signature", "")
            elif kind == "message_delta":
                data.setdefault("usage", {}).update(event.get("usage") or {})
                data["stop_reason"] = (event.get("delta") or {}).get("stop_reason") or data.get("stop_reason")
            elif kind == "message_stop":
                ended = True
            elif kind == "error":
                raise ProviderError("Claude reported an error part way through; nothing was run.")
        if not ended:
            raise ProviderError("The reply was cut off before it finished; nothing was run.")
        for index, text in arguments.items():
            try:
                blocks[index]["input"] = json.loads(text) if text else {}
            except ValueError:
                raise ProviderError("Claude sent unreadable arguments; nothing was run.") from None
        data["content"] = [blocks[i] for i in sorted(blocks)]
        return data

    def complete(self, system: str, messages: list, tools: list, on_text=None) -> Reply:
        """Call the model once and append its turn to `messages`."""
        headers = self.headers()
        body = {"model": self.model, "max_tokens": 16000, "system": system, "messages": messages}
        if tools:
            body["tools"] = [{"name": t["name"], "description": t.get("description", ""),
                              "input_schema": parameters_of(t)} for t in tools]
        if self.model.startswith(_FALLBACK_MODELS):
            headers["anthropic-beta"] = "server-side-fallback-2026-07-01"
            body["fallbacks"] = "default"
        data = self._streamed(body, headers, on_text) if on_text \
            else post_json(URL, body, headers, timeout=self.timeout)
        usage.record("claude", data.get("usage"))
        stop, content = data.get("stop_reason"), data.get("content") or []
        if stop == "refusal":
            raise ProviderError("Claude declined this request.")
        if stop == "max_tokens":
            raise ProviderError("The reply was cut off before it finished; nothing was run.")
        if stop not in ("end_turn", "tool_use", "stop_sequence"):
            raise ProviderError(f"Claude stopped unexpectedly ({stop}); nothing was run.")
        # Replayed unchanged: thinking blocks are only valid as they arrived.
        messages.append({"role": "assistant", "content": content})
        calls = [ToolCall(b["id"], b["name"], b.get("input"))
                 for b in content if b.get("type") == "tool_use"] if stop == "tool_use" else []
        served = str(data.get("model") or "")  # a stand-in answers when the chosen model declines
        note = (f"{served} answered instead of {self.model}, which declined."
                if served and not served.startswith(self.model) else "")
        return Reply("".join(b.get("text", "") for b in content if b.get("type") == "text").strip(), calls, note)

    def add_results(self, messages: list, results: list) -> None:
        """All results of one turn go back together, in one user message."""
        messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": call.id, "content": text, "is_error": failed}
            for call, text, failed in results]})
