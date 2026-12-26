"""Every look at the screen is listed, and a pause means no look at all."""
from core.screen_context import ScreenContext, ScreenContextEngine, ScreenScope


class Provider:
    looked = 0

    def observe(self, scope, policy, screenshot=False):
        self.looked += 1
        return ScreenContext(active_process="code.exe", active_window_title="secret plan.txt",
                             screenshot=b"jpeg" if screenshot else None)


def engine():
    found = ScreenContextEngine(Provider())
    found.set_scope(ScreenScope.WINDOW)
    return found


def test_each_look_is_listed_without_the_picture():
    screen = engine()
    screen.observe(force=True)
    screen.observe(force=True, screenshot=True)
    assert [(entry["app"], entry["picture"]) for entry in screen.history] == [("code.exe", False), ("code.exe", True)]
    assert "jpeg" not in str(list(screen.history)) and "secret plan" not in str(list(screen.history))
    screen.history.clear()
    assert not screen.history


def test_history_is_bounded():
    screen = engine()
    for _ in range(screen.HISTORY + 5):
        screen.observe(force=True)
    assert len(screen.history) == screen.HISTORY


def test_paused_means_nothing_is_looked_at_until_resumed():
    screen = engine()
    before = screen.generation
    screen.pause(True)
    seen = screen.observe(force=True, screenshot=True)
    assert seen.privacy_flags == ["paused"] and screen.provider.looked == 0 and not seen.screenshot
    assert screen.generation != before, "a picture waiting to be sent is dropped"
    screen.pause(False)
    assert screen.observe(force=True).active_process == "code.exe"


def test_choosing_a_scope_again_ends_a_pause():
    screen = engine()
    screen.pause(True)
    screen.set_scope(ScreenScope.WINDOW)
    assert not screen.paused
