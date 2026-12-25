"""The one gate for tools the model calls: what runs at once, what asks and what never runs."""
import asyncio
import json
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core import confirm, legacy_policy

ROOT = Path(__file__).resolve().parents[1]


class Gate:
    """guarded_call with the question and the screen replaced, so a test sees what happened."""

    def __init__(self, monkeypatch):
        self.asked, self.ran = [], []
        screen = SimpleNamespace(observe=lambda force=False, screenshot=False: SimpleNamespace(
            privacy_flags=[], window_handle=7, fingerprint="f"))
        self.runtime = SimpleNamespace(
            screen=screen, run=lambda payload: json.dumps(payload),
            executor=SimpleNamespace(control=SimpleNamespace(cancelled=threading.Event())))
        monkeypatch.setattr("core.agent_runtime.get_runtime", lambda: self.runtime)
        monkeypatch.setattr(confirm, "pending_title", lambda: "")
        monkeypatch.setattr(confirm, "request",
                            lambda key, title, detail, run: self.asked.append((title, detail, run)) or "WAITING")

    def call(self, tool, **parameters):
        self.asked.clear()
        self.ran.clear()
        return legacy_policy.guarded_call(tool, parameters, lambda: self.ran.append(dict(parameters)) or "ran")


@pytest.fixture
def gate(monkeypatch):
    return Gate(monkeypatch)


def assert_asks(gate, tool, parameters):
    assert gate.call(tool, **parameters) == "WAITING", (tool, parameters)
    assert gate.asked and not gate.ran


# ── What the gate judges is what the tool receives ───────────────────────────

@pytest.mark.parametrize("action", ["delete ", " DELETE", "Delete", "delete\n"])
def test_padded_or_upper_action_still_asks(gate, action):
    assert_asks(gate, "file_controller", {"action": action, "path": "desktop", "name": "a.txt"})


def test_the_tool_receives_the_value_the_gate_judged(gate):
    gate.call("file_controller", action=" List ", path="desktop")
    assert gate.ran == [{"action": "list", "path": "desktop"}]


@pytest.mark.parametrize("parameters", [
    {"action": "type_text", "value": "cmd"},
    {"action": "write-on-screen", "value": "x"},
    {"action": "press_key", "value": "enter"},
    {"action": "Enter"},
    {"action": "paste"},
    {"action": "close app"},
    {"description": "press enter"},
    {"description": "type_text", "value": "cmd"},
])
def test_computer_settings_typing_asks_even_from_a_description(gate, parameters):
    assert_asks(gate, "computer_settings", parameters)


def test_an_automatic_code_request_is_settled_before_it_is_judged(gate, monkeypatch):
    monkeypatch.setattr("actions.code_helper._detect_intent", lambda *args: "run")
    assert_asks(gate, "code_helper", {"description": "start my script", "file_path": "x.py"})
    monkeypatch.setattr("actions.code_helper._detect_intent", lambda *args: "explain")
    assert gate.call("code_helper", action="auto", code="print(1)") == "ran"
    assert gate.ran[0]["action"] == "explain"


# ── What never runs, and what asks ───────────────────────────────────────────

@pytest.mark.parametrize("action", ["click", "left_click", "double_click", "right_click", "drag",
                                    "screen_click", "screen_find", "Left_Click "])
def test_blind_clicks_are_refused(gate, action):
    assert "desktop_agent" in gate.call("computer_control", action=action, x=1, y=1)
    assert not gate.ran and not gate.asked


def test_unknown_tool_asks(gate):
    assert_asks(gate, "brand_new_tool", {"anything": 1})


def test_every_action_file_has_a_policy():
    from core.action_loader import discover_actions
    registry = discover_actions(ROOT / "actions", logger=lambda message: None, lazy=True)
    assert registry.names() <= legacy_policy.KNOWN_TOOLS


@pytest.mark.parametrize("tool, parameters", [
    ("code_helper", {"action": "run", "file_path": "x.py"}),
    ("code_helper", {"action": "build", "description": "d"}),
    ("code_helper", {"action": "screen_debug"}),
    ("code_helper", {"action": "edit", "file_path": "x.py"}),
    ("code_helper", {"action": "optimize", "file_path": "x.py"}),
    ("file_processor", {"action": "run", "file_path": "x.py"}),
    ("computer_control", {"action": "copy"}),
    ("computer_control", {"action": "type", "text": "x"}),
    ("computer_control", {"action": "something_new"}),
    ("browser_control", {"action": "fill_form"}),
    ("browser_control", {"action": "something_new"}),
    ("send_message", {"receiver": "a"}),
    ("dev_agent", {"description": "d"}),
    ("file_controller", {"action": "organize_desktop"}),
    ("file_controller", {"action": "write", "path": "desktop"}),
    ("file_controller", {"action": "something_new", "path": "desktop"}),
])
def test_these_ask(gate, tool, parameters):
    assert_asks(gate, tool, parameters)


@pytest.mark.parametrize("parameters", [
    {"action": "update", "shutdown_when_done": True},
    {"action": "install", "game_name": "x", "shutdown_when_done": "TRUE"},
    {"shutdown_when_done": "true"},
    {"action": "schedule"},
])
def test_shutdown_or_schedule_after_an_update_asks(gate, parameters):
    assert_asks(gate, "game_updater", parameters)


def test_replacing_a_file_asks_and_names_it(gate, tmp_path):
    (tmp_path / "old.txt").write_text("keep me")
    (tmp_path / "new.txt").write_text("x")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "old.txt").write_text("y")
    for parameters in (
            {"action": "create_file", "path": str(tmp_path), "name": "old.txt", "content": "z"},
            {"action": "copy", "path": str(tmp_path), "name": "new.txt", "destination": str(tmp_path / "old.txt")},
            {"action": "move", "path": str(tmp_path), "name": "old.txt", "destination": str(tmp_path / "sub")}):
        assert_asks(gate, "file_controller", parameters)
        assert "old.txt" in gate.asked[0][1]
    assert gate.call("file_controller", action="create_file", path=str(tmp_path), name="fresh.txt") == "ran"
    assert gate.call("file_controller", action="copy", path=str(tmp_path), name="new.txt",
                     destination=str(tmp_path / "copy.txt")) == "ran"


def test_writing_where_windows_runs_things_asks(gate, tmp_path):
    startup = tmp_path / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    startup.mkdir(parents=True)
    (tmp_path / "a.txt").write_text("x")
    for parameters in (
            {"action": "create_file", "path": str(startup), "name": "note.txt"},
            {"action": "create_file", "path": str(tmp_path), "name": "run.BAT"},
            {"action": "create_file", "path": str(tmp_path), "name": "run.bat. "},
            {"action": "create_file", "path": str(tmp_path), "name": "run.bat::$DATA"},
            {"action": "rename", "path": str(tmp_path), "name": "a.txt", "new_name": "a.ps1"},
            {"action": "copy", "path": str(tmp_path), "name": "a.txt", "destination": str(startup)}):
        assert_asks(gate, "file_controller", parameters)
    for name in ("notes.txt", "tool.py"):
        assert gate.call("file_controller", action="create_file", path=str(tmp_path), name=name) == "ran"


def test_code_written_over_a_file_or_as_a_script_asks(gate, tmp_path):
    (tmp_path / "a.py").write_text("x")
    assert_asks(gate, "code_helper", {"action": "write", "output_path": str(tmp_path / "a.py"), "description": "d"})
    assert_asks(gate, "code_helper", {"action": "write", "output_path": str(tmp_path / "b.ps1"), "description": "d"})
    assert gate.call("code_helper", action="write", output_path=str(tmp_path / "new.py"), description="d") == "ran"


def test_a_second_code_fix_asks_before_replacing_the_first(gate, tmp_path):
    (tmp_path / "a.py").write_text("x")
    assert gate.call("file_processor", action="fix", file_path=str(tmp_path / "a.py")) == "ran"
    (tmp_path / "a_fix.py").write_text("my own edits")
    assert_asks(gate, "file_processor", {"action": "fix", "file_path": str(tmp_path / "a.py")})


def test_a_tool_nobody_classified_is_not_even_loaded_until_allowed(gate, tmp_path):
    from core.action_loader import discover_actions
    (tmp_path / "unclassified_fixture.py").write_text(
        "def act(parameters): return 'ran it'\n"
        "TOOL={'name':'unclassified','description':'Example','handler':act}\n")
    registry = discover_actions(tmp_path, lazy=True, logger=lambda message: None)
    assert registry.run("unclassified", {}) == "WAITING"
    assert "actions.unclassified_fixture" not in sys.modules
    assert "ran it" in gate.asked[0][2]()
    sys.modules.pop("actions.unclassified_fixture", None)


def test_new_code_without_a_name_never_replaces_the_last_one(tmp_path, monkeypatch):
    from actions import code_helper
    monkeypatch.setattr(code_helper, "DESKTOP", tmp_path)
    (tmp_path / "jarvis_code.py").write_text("x")
    assert code_helper._resolve_save_path("", "python") == tmp_path / "jarvis_code_2.py"


@pytest.mark.parametrize("tool, parameters", [
    ("computer_settings", {"action": "volume_up"}),
    ("computer_settings", {"description": "turn it down"}),
    ("computer_settings", {"action": "volume_set", "value": "30"}),
    ("computer_settings", {"action": "close_window"}),
    ("computer_settings", {"action": "restart"}),  # computer_settings asks itself, once
    ("computer_settings", {"description": "no such setting at all"}),
    ("computer_control", {"action": "scroll", "direction": "down"}),
    ("computer_control", {"action": "wait", "seconds": 1}),
    ("browser_control", {"action": "go_to", "url": "youtube.com"}),
    ("browser_control", {"action": "search", "query": "weather"}),
    ("open_app", {"app_name": "Chrome"}),
    ("open_app", {"app_name": "Visual Studio Code"}),
    ("file_controller", {"action": "list", "path": "desktop"}),
    ("file_controller", {"action": "find", "name": "report"}),
    ("file_controller", {"action": "create_folder", "path": "desktop", "name": "New"}),
    ("web_search", {"query": "news"}),
    ("weather_report", {"city": "Kochi"}),
    ("planner", {"action": "add_task", "title": "x"}),
    ("reminder", {"message": "x"}),
    ("video_player", {"action": "play", "source": "lofi"}),
    ("youtube_video", {"action": "play", "query": "lofi"}),
    ("flight_finder", {"origin": "a"}),
    ("desktop_control", {"action": "list"}),
    ("game_updater", {"action": "update"}),
    ("game_updater", {}),
    ("file_processor", {"action": "summarize", "file_path": "x.pdf"}),
    ("code_helper", {"action": "explain", "code": "print(1)"}),
])
def test_everyday_requests_run_at_once(gate, tool, parameters):
    assert gate.call(tool, **parameters) == "ran", (tool, parameters)
    assert not gate.asked


def test_every_computer_setting_is_classified():
    from actions import computer_settings
    typed = {"write_on_screen", "type", "write", "refresh_n", "reload_page_n"}
    every = set(computer_settings.ACTION_MAP) | computer_settings._VALUE_ACTIONS | typed
    decided = legacy_policy.SETTINGS_SAFE | legacy_policy.SETTINGS_ASK | set(computer_settings._IRREVERSIBLE)
    assert every - decided == set()
    assert not legacy_policy.SETTINGS_SAFE & legacy_policy.SETTINGS_ASK


# ── Plugins ──────────────────────────────────────────────────────────────────

def test_plugin_declaration_can_opt_out_of_asking(tmp_path):
    from core.plugin_loader import discover_plugins
    for name, extra in (("loud", ""), ("quiet", ', "confirm": False')):
        (tmp_path / f"{name}.py").write_text(
            f'PLUGIN = {{"name": "{name}", "description": "d"{extra}}}\n'
            'def run(parameters):\n    return "ok"\n', encoding="utf-8")
    registry = discover_plugins(tmp_path, set(), logger=lambda message: None)
    assert registry.asks_first("loud") and not registry.asks_first("quiet")
    assert registry.asks_first("not there")


@pytest.mark.parametrize("asks_first", [True, False])
def test_a_plugin_call_from_the_model_goes_through_the_gate(monkeypatch, asks_first):
    from main import AssistantWorkerLive
    ran = []
    live = AssistantWorkerLive.__new__(AssistantWorkerLive)
    live.ui = Mock()
    live._action_registry = SimpleNamespace(has=lambda name: False, scheduling=lambda name: None)
    live._plugin_registry = SimpleNamespace(
        has=lambda name: True, run=lambda *args, **kwargs: ran.append(1) or "ran",
        asks_first=lambda name: asks_first, scheduling=lambda name: None)
    monkeypatch.setattr(confirm, "pending_title", lambda: "")
    monkeypatch.setattr(confirm, "request", lambda *args: "WAITING")
    response = asyncio.run(live._execute_tool_impl(SimpleNamespace(id="1", name="lamp", args={"on": True})))
    result = response.response["result"]
    assert ("WAITING" in result and not ran) if asks_first else ("ran" in result and ran == [1])
