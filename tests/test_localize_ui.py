"""Widgets change language at once, and back, without touching what the user wrote."""
import pytest
from PyQt6.QtCore import QSize
from PyQt6.QtGui import QResizeEvent
from PyQt6.QtWidgets import QApplication, QLabel, QLineEdit, QListWidget, QPushButton, QVBoxLayout, QWidget

from core import i18n
from widgets import localize
from widgets.ui_kit import Dropdown


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def screen(qapp):
    i18n.set_language("en", save=False)
    localize.install(qapp)
    i18n.set_language("en", save=False)
    window = QWidget()
    box = QVBoxLayout(window)
    window.title, window.button = QLabel("Settings"), QPushButton("Cancel")
    window.entry, window.mine = QLineEdit(), QLabel("my own words")
    window.choice, window.listing = Dropdown(), QListWidget()
    window.entry.setPlaceholderText("Search")
    window.button.setToolTip("Close")
    window.choice.addItems(["off", "day"])
    window.listing.addItem("Nothing has finished yet.")
    for part in (window.title, window.button, window.entry, window.mine, window.choice, window.listing):
        box.addWidget(part)
    window.show()
    yield window
    window.close()
    i18n.set_language("en", save=False)


def test_switching_translates_everything_and_switching_back_restores_it(screen):
    i18n.set_language("ml", save=False)
    assert screen.title.text() == "ക്രമീകരണങ്ങൾ"
    assert screen.button.text() != "Cancel" and screen.button.toolTip() != "Close"
    assert screen.entry.placeholderText() != "Search" and screen.listing.item(0).text() != "Nothing has finished yet."
    assert screen.mine.text() == "my own words"
    i18n.set_language("en", save=False)
    assert (screen.title.text(), screen.button.text(), screen.button.toolTip()) == ("Settings", "Cancel", "Close")


def test_words_set_after_the_switch_are_translated_too(screen, qapp):
    i18n.set_language("ml", save=False)
    screen.title.setText("Privacy")
    for _ in range(3):
        qapp.processEvents()
    assert screen.title.text() == i18n.tr("Privacy") != "Privacy"


def test_the_bundled_font_draws_malayalam(qapp):
    from PyQt6.QtGui import QFont, QFontMetrics, QRawFont
    families = localize.load_fonts()
    assert any("Malayalam" in f for f in families)
    raw = QRawFont.fromFont(QFont(families[0], 12))
    assert all(raw.supportsCharacter(ord(c)) for c in "മലയാളം ക്രമീകരണങ്ങൾ ൺൻർൽൾ")
    assert QFontMetrics(QFont(families[0], 12)).height() >= 16


def test_the_tray_menu_and_a_refilled_list_are_translated(window, app):
    from PyQt6.QtWidgets import QListWidget

    from widgets.workspace import _items

    listing = QListWidget(window)
    i18n.set_language("ml")
    _items(listing, [], "Nothing has finished yet.")
    for _ in range(3):
        app.processEvents()
    assert listing.item(0).text() == i18n.translate("Nothing has finished yet.") != "Nothing has finished yet."
    words = [action.text() for action in window._tray.contextMenu().actions() if action.text()]
    assert i18n.translate("Quit") in words and "Quit" not in words


def _as_wide_as(window, monkeypatch, width):
    """Tell the window its width: a real one cannot get wider than the screen, 1024 px on the Windows runner."""
    monkeypatch.setattr(window, "width", lambda: width)
    window.resizeEvent(QResizeEvent(QSize(width, 800), window.size()))


def test_the_sidebar_folds_in_a_narrow_window_and_opens_again(window, monkeypatch):
    _as_wide_as(window, monkeypatch, 900)
    assert window._sidebar.folded
    _as_wide_as(window, monkeypatch, 1240)
    assert not window._sidebar.folded


def test_a_fold_the_user_chose_survives_a_resize(window, monkeypatch):
    _as_wide_as(window, monkeypatch, 1240)
    window._sidebar.toggle()
    _as_wide_as(window, monkeypatch, 1300)
    assert window._sidebar.folded


def test_a_screen_with_its_own_actions_or_window_attribute_is_still_translated(screen, qapp):
    part = QWidget(screen)
    part.actions, part.window = {}, screen
    inside = QLabel("Settings", part)
    part.show()
    i18n.set_language("ml")
    for _ in range(3):
        qapp.processEvents()
    assert inside.text() == i18n.translate("Settings")
    part.setToolTip("Close")  # through the event filter this time
    for _ in range(3):
        qapp.processEvents()
    assert part.toolTip() == i18n.translate("Close")


def test_dropdowns_keep_english_values_so_saved_settings_stay_valid(qapp):
    i18n.set_language("en", save=False)
    localize.install(qapp)
    box = Dropdown()
    box.addItems(["Dark", "Light"])
    box.show()
    i18n.set_language("ml", save=False)
    for _ in range(3):
        qapp.processEvents()
    box.grab()  # draws the translation
    assert box.currentText() == "Dark"
    box.setCurrentText("Light")
    assert box.currentText() == "Light" and box.itemText(0) == "Dark"


def test_the_overlay_pauses_and_resumes_in_malayalam(qapp):
    from widgets.agent_overlay import AgentOverlay

    calls = []
    overlay = AgentOverlay()
    overlay.set_callbacks(on_pause=lambda: calls.append("pause"), on_resume=lambda: calls.append("resume"))
    i18n.set_language("ml", save=False)
    localize.translate_tree(overlay)
    overlay.pause_btn.click()
    localize.translate_tree(overlay)
    overlay.pause_btn.click()
    assert calls == ["pause", "resume"]


def test_the_task_manager_opens_the_planner(window, app, monkeypatch):
    from PyQt6.QtWidgets import QPushButton

    opened = []
    monkeypatch.setattr("widgets.planner_dialog.open_planner", lambda parent: opened.append(parent))
    window.show_page("tasks")
    window._places["tasks"].tabs.cornerWidget().click()
    assert opened == [window] and isinstance(window._places["tasks"].tabs.cornerWidget(), QPushButton)


def test_a_switch_is_tall_enough_for_its_translated_description(qapp):
    from widgets.ui_kit import Switch

    switch = Switch("Settings", "A short line.")
    i18n.set_language("ml", save=False)
    long = i18n.translate("Every ten minutes, look for important mail and meetings about to start. "
                          "This reads from the connected services.")
    switch.hint = ("Every ten minutes, look for important mail and meetings about to start. "
                   "This reads from the connected services.")
    i18n.set_language("en", save=False)
    english = switch.heightForWidth(260)
    i18n.set_language("ml", save=False)
    assert long != switch.hint and switch.heightForWidth(260) > english


def test_a_provider_warning_survives_a_refresh_in_malayalam(window, app):
    i18n.set_language("ml", save=False)
    window._show_provider()
    app.processEvents()
    window._provider_problem = "No connection"
    window._show_provider()
    assert window._provider_problem == "No connection"
