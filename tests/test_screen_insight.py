"""What is wrong on screen is read from the controls, and a new error stops the work."""
import pytest

from actions.desktop_agent import desktop_agent
from core import screen_insight as insight
from core.action_executor import ActionExecutor
from core.agent_actions import Action
from core.screen_context import Element, ScreenContext, ScreenContextEngine, ScreenScope


def element(eid, name, role="Text", **more):
    return Element(eid, name, role, (0, 0, 10, 10), **more)


def screen(*elements, process="code.exe", title="main.py - shop - Visual Studio Code", **more):
    return ScreenContext(active_process=process, active_window_title=title, window_handle=1,
                         visible_elements=list(elements), **more)


BROKEN = screen(element("1", "Save", "Button"), element("2", "Import failed: module 'shop' not found"),
                element("3", "Unsaved changes will be lost", parent_id="4"),
                element("4", "Run error", "Window", parent_id="1"),
                element("5", "# handle the error here", "Edit"), element("6", "[protected]", password=True))


def test_errors_warnings_dialogs_and_buttons_are_named():
    assert insight.errors(BROKEN) == ["Import failed: module 'shop' not found", "Run error"]
    assert insight.warnings(BROKEN) == ["Unsaved changes will be lost"]
    assert insight.dialogs(BROKEN) == ["Run error"]
    said = insight.describe(BROKEN)
    assert "code editor" in said and "Import failed" in said and "Save" in said
    assert "protected" not in said and "handle the error" not in said, "text being edited is not a message"


@pytest.mark.parametrize("process, kind", [("chrome.exe", "web browser"), ("WindowsTerminal.exe", "terminal"),
                                           ("EXCEL.EXE", "office program"), ("thing.exe", "program")])
def test_the_application_is_recognised(process, kind):
    assert insight.application(process) == kind


def test_a_quiet_screen_says_there_is_nothing_wrong_to_see():
    assert "No error message is visible" in insight.describe(screen(element("1", "Run", "Button")))


def test_changes_are_reported():
    after = screen(element("1", "Save", "Button"), element("9", "Saved"), title="main.py saved")
    said = insight.changes(screen(element("1", "Save", "Button")), after)
    assert "Appeared: Saved" in said and "title" in said
    assert insight.changes(after, after) == "Nothing changed."


class Provider:
    def __init__(self, *screens):
        self.screens = list(screens)

    def observe(self, scope, policy, screenshot=False):
        return self.screens.pop(0) if len(self.screens) > 1 else self.screens[0]


def engine(*screens):
    found = ScreenContextEngine(Provider(*screens))
    found.set_scope(ScreenScope.WINDOW)
    return found


def test_diagnose_reads_the_shared_window(monkeypatch):
    from types import SimpleNamespace
    from actions import desktop_agent as module
    monkeypatch.setattr(module, "get_runtime", lambda: SimpleNamespace(screen=engine(BROKEN), emit=lambda e: None))
    assert "Import failed" in desktop_agent({"operation": "diagnose"})


def test_diagnose_says_nothing_when_sharing_is_off(monkeypatch):
    from types import SimpleNamespace
    from actions import desktop_agent as module
    monkeypatch.setattr(module, "get_runtime",
                        lambda: SimpleNamespace(screen=ScreenContextEngine(Provider(BROKEN)), emit=lambda e: None))
    said = desktop_agent({"operation": "diagnose"})
    assert "Import failed" not in said and "not shared" in said


class Adapter:
    def needs_screen(self, action):
        return True

    def perform(self, action, context, element):
        return "Clicked."

    def verify(self, action, before, after, element, receipt):
        return True


@pytest.mark.parametrize("after, status", [
    (screen(element("1", "Save", "Button"), element("2", "Could not save: access denied")), "unverified"),
    (screen(element("1", "Save", "Button"), element("2", "Saved")), "completed")])
def test_a_new_error_after_an_action_stops_it_counting_as_done(after, status):
    before = screen(element("1", "Save", "Button"))
    result = ActionExecutor(engine(before, after), Adapter()).execute(
        Action.from_dict({"type": "FocusWindow", "target": "", "reason": "test"}))
    assert result.status == status
    assert ("access denied" in result.message) == (status == "unverified")


def test_an_error_that_was_already_there_changes_nothing():
    result = ActionExecutor(engine(BROKEN), Adapter()).execute(
        Action.from_dict({"type": "FocusWindow", "target": "", "reason": "test"}))
    assert result.status == "completed"


def test_a_question_about_the_screen_carries_what_the_controls_say():
    said = insight.with_question("What is wrong?", BROKEN)
    assert said.startswith("What is wrong?") and "Import failed" in said
    assert "[OUTSIDE DATA " in said, "other programs' words are data"
