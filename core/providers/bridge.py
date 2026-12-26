"""Connects ChatAgent to the running app (kept out of main.py)."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from core.providers import build_provider, context, current_provider
from core.providers.base import ProviderError
from core.providers.chat_agent import ChatAgent
from core.speech_chunks import Sentences
from memory.config_manager import load_api_keys
from memory.memory_manager import load_memory

# These only work inside a live Gemini session.
SESSION_ONLY_TOOLS = {"screen_process"}


def uses_other_provider() -> bool:
    return current_provider(load_api_keys()) != "gemini"


class ProviderBridge:
    def __init__(self, app):
        self.app = app  # a weak proxy in the app, so this adds no reference cycle
        self._generation = None
        self._working = False  # a request is being prepared or answered
        self._reports: list = []  # what the app has to tell once that request is done
        self.agent = ChatAgent(self._run_tool, self._cancelled, self._note)

    def submit(self, text: str) -> None:
        """Thread-safe entry point for typed or locally recognised text."""
        loop = getattr(self.app, "_loop", None)
        if loop:
            asyncio.run_coroutine_threadsafe(self.handle(text), loop)
        else:
            self.app.ui.write_log("SYS: Still starting up — try again in a moment.")

    def report(self, note: str) -> None:
        """Thread-safe: tell the model what came of something, such as an allowed action.

        These are not the user's words. They neither redirect a running request nor enter
        the saved conversation with what they carry."""
        loop = getattr(self.app, "_loop", None)
        if loop:
            asyncio.run_coroutine_threadsafe(self.handle(note, from_app=True), loop)

    async def handle(self, text: str, from_app: bool = False) -> None:
        if from_app and self._working:
            self._reports.append(text)
            return
        if self.agent.busy and not self._cancelled():
            self.agent.steer(text)  # reaches the AI with the next step's result
            return
        if not self.agent.busy:
            self._generation = getattr(self.app, "_tool_generation", 0)
        trouble = ""  # with the service itself, shown in the header until it answers again
        self._working = True
        speech = self._speech()
        try:
            config = load_api_keys()
            provider = build_provider(config)
            tools = [d for d in self.app._tool_declarations() if d["name"] not in SESSION_ONLY_TOOLS]
            from core.resource_governor import get_resource_governor
            policy = get_resource_governor().get_effective_policy()
            self.app.ui.set_state("THINKING")
            reply = await self.agent.ask(provider, text, tools, name=self.app._asst_name,
                                         image=await asyncio.to_thread(self._screen_picture),
                                         max_turns=policy.history_turns,
                                         context=context.build(config, await asyncio.to_thread(load_memory), query=text),
                                         keep=text.partition("\n")[0] if from_app else None,
                                         **({"on_text": speech.feed} if speech else {}))
        except asyncio.CancelledError:
            reply, trouble = "Stopped.", None
        except ProviderError as exc:
            reply = str(exc)
            if exc.kind != "reply":
                trouble = reply
        except Exception as exc:  # never lose the run loop to one bad request
            reply = f"That request failed ({type(exc).__name__})."
        self._working = False
        if trouble is not None:
            self.app.ui.set_provider_problem(trouble)
        aloud = True
        if speech and trouble == "" and reply and speech.text.rstrip().endswith(reply):
            speech.finish()  # it has been spoken as it arrived
            aloud = False
        self._say(reply or "Done.", aloud)
        late = self.agent.take_notes()  # said after the last step: a request of its own
        if late and not self._cancelled():
            await self.handle(late)
        if self._reports and not self._working:
            if self._cancelled():
                self._reports.clear()  # "stop" also means: say no more about it
            else:
                await self.handle(self._reports.pop(0), from_app=True)

    def _speech(self):
        """Speaks the reply while it is written, when replies are spoken on this PC."""
        if not getattr(self.app, "_offline_active", False):
            return None
        generation = self._generation

        def speak(part):
            if getattr(self.app, "_tool_generation", 0) == generation:
                self.app._offline_voice.speak(part, int(self.app._target_volume * 100))

        return Sentences(speak)

    def _screen_picture(self):
        """The shared window, only when the user opted in to sending pictures."""
        from core.agent_runtime import get_runtime
        from core.screen_context import ScreenScope
        runtime = get_runtime()
        if not runtime.stream.active or runtime.screen.scope != ScreenScope.WINDOW:
            return None
        try:
            return runtime.screen.observe(force=True, screenshot=True).screenshot
        except Exception:
            return None

    async def _run_tool(self, call):
        response = await self.app._execute_tool(SimpleNamespace(id=call.id, name=call.name, args=call.args))
        data = response.response or {}
        return data.get("result", data), data.get("status") in ("failed", "stopped")

    def _note(self, words: str) -> None:
        self.app.ui.write_log(f"SYS: {words}")

    def _cancelled(self) -> bool:
        return getattr(self.app, "_tool_generation", 0) != self._generation

    def _say(self, reply: str, aloud: bool = True) -> None:
        line = f"{self.app._asst_name}: {reply}"
        self.app.ui.write_log(line)
        self.app.ui.set_transcript(line)
        if aloud and getattr(self.app, "_offline_active", False):
            self.app._offline_voice.speak(reply, int(self.app._target_volume * 100))
        self.app.ui.set_state("LISTENING")
