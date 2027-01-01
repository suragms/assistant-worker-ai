"""The first start and the panels over the main window, used the way a person uses them."""
import json
import threading
from datetime import datetime
from types import SimpleNamespace

import pytest
from PyQt6.QtCore import QEvent, QMimeData, QPointF, Qt
from PyQt6.QtGui import QColor, QKeyEvent, QMouseEvent
from PyQt6.QtWidgets import QApplication, QPushButton

import theme
from core import confirm, secret_store
from widgets.conversation_log import YOU
from widgets.sheet import open_sheets


def press(widget, key, text=""):
    for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QApplication.sendEvent(widget, QKeyEvent(kind, key, Qt.KeyboardModifier.NoModifier, text))


def press_beside(sheet):
    where = QPointF(3, 3)
    assert not sheet.card.geometry().contains(where.toPoint())
    QApplication.sendEvent(sheet, QMouseEvent(QEvent.Type.MouseButtonPress, where, sheet.mapToGlobal(where),
                                              Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                                              Qt.KeyboardModifier.NoModifier))


def button(sheet, text):
    return next(one for one in sheet.findChildren(QPushButton) if one.text() == text)


@pytest.fixture
def settings(tmp_path, monkeypatch):
    """Settings, memory and models of their own, as every part of the app sees them."""
    import core.offline_fallback as fallback
    import memory.config_manager as config
    import memory.memory_manager as memory
    import ui as interface
    path = tmp_path / "config" / "api_keys.json"
    path.parent.mkdir()
    path.write_text(json.dumps({"os_system": "windows", "gemini_api_key": "first-key"}))
    monkeypatch.setattr(config, "CONFIG_FILE", path)
    monkeypatch.setattr(config, "CONFIG_DIR", path.parent)
    monkeypatch.setattr(interface, "API_FILE", path)
    monkeypatch.setattr(memory, "MEMORY_PATH", tmp_path / "memory.json")
    real = fallback.ModelManager
    monkeypatch.setattr(fallback, "ModelManager", lambda *_: real(tmp_path / "models"))
    return SimpleNamespace(path=path, read=lambda: json.loads(path.read_text()), models=real(tmp_path / "models"))


@pytest.fixture
def window(settings, ui, app):
    ui._win.show_page("assistant")
    ui._win.show()
    app.processEvents()
    return ui._win


@pytest.fixture
def restore_theme():
    yield
    theme.apply_ui_accent(theme.DEFAULT_UI_COLOR)
    theme.set_theme("Dark")


def top(window):
    return open_sheets(window.centralWidget())[-1]


# ── The first start ──────────────────────────────────────────────────────────

@pytest.fixture
def first_start(settings, app, stored, monkeypatch):
    """The window as it comes up when nothing is set up yet."""
    from core.paths import FACE_MODEL_PATH
    from ui import AssistantWorkerUI
    from widgets import motion
    settings.path.unlink()
    monkeypatch.setattr("widgets.agent_controls.QSettings", stored)
    shown = AssistantWorkerUI(str(FACE_MODEL_PATH))
    motion.set_reduced(True)
    shown._win.show()
    app.processEvents()
    yield shown._win
    shown._win._agent_controls.shutdown()
    shown._win._tray.hide()
    shown._win._is_quitting = True
    shown._win.close()
    shown._win.deleteLater()


def test_first_start_asks_for_a_key_and_then_opens_with_the_name(first_start, settings):
    window, sheet = first_start, first_start._overlay
    assert open_sheets(window.centralWidget()) == [sheet] and QApplication.focusWidget() is sheet.called
    assert window._stage._opened == 0, "the opening belongs to the moment when the assistant is there"
    press_beside(sheet)
    window._escape()
    assert window._overlay is sheet and sheet.isVisible(), "there is nothing to go back to"

    sheet.called.setText("Sam")
    press(sheet.called, Qt.Key.Key_Return)
    assert not sheet.problem.isHidden() and QApplication.focusWidget() is sheet.key
    assert not settings.path.exists() and not window._ready
    press(sheet.key, Qt.Key.Key_K, "k")
    assert sheet.problem.isHidden() and sheet.key.text() == "k"
    press(sheet.key, Qt.Key.Key_Return)
    assert window._ready and window._overlay is None and not open_sheets(window.centralWidget())
    stored = settings.read()["gemini_api_key"]  # encrypted on Windows
    assert secret_store.reveal(stored) == "k" and settings.read()["user_name"] == "Sam"
    assert stored.startswith(secret_store.PREFIX) == secret_store.AVAILABLE
    assert window._stage._opened == 1 and "Sam" in window._stage.greeting.accessibleName()
    assert window._stage.state.accessibleName() == "Connecting"


def test_offline_start_offers_the_speech_model_before_the_opening(first_start, settings):
    window = first_start
    button(window._overlay, "Use offline").click()
    models = top(window)
    assert models.title.text() == "Offline voice and models" and window._stage._opened == 0
    window._escape()
    assert window._stage._opened == 1 and window._mode == "OFFLINE"
    assert settings.read()["voice_mode"] == "offline"


@pytest.mark.parametrize("chosen", [False, True])
def test_another_ai_ends_the_setup_only_when_one_was_chosen(first_start, settings, monkeypatch, chosen):
    def dialog(_parent, _changed):
        if chosen:
            settings.path.write_text(json.dumps(settings.read() | {"ai_provider": "claude"}))
        return chosen
    monkeypatch.setattr("widgets.ai_provider_dialog.open_ai_provider_dialog", dialog)
    window = first_start
    button(window._overlay, "Use another AI").click()
    assert window._ready is chosen and (window._overlay is None) is chosen
    if chosen:  # it hears on this PC, and that needs a model too
        assert window._mode == "OFFLINE" and top(window).title.text() == "Offline voice and models"


def test_a_rejected_key_is_asked_for_again_without_starting_over(window, ui, app, settings):
    ui.prompt_reconfig()
    app.processEvents()
    sheet = window._overlay
    assert "did not accept" in sheet.title.text() and sheet.called.parent() is None
    assert QApplication.focusWidget() is sheet.key
    sheet.key.setText("second-key")
    button(sheet, "Start").click()
    assert window._ready and secret_store.reveal(settings.read()["gemini_api_key"]) == "second-key"


# ── The question before something that cannot be undone ──────────────────────

@pytest.fixture
def answers(monkeypatch):
    given = []
    monkeypatch.setattr(confirm, "resolve", given.append)
    return given


def test_nothing_is_allowed_by_accident(window, answers):
    window._show_confirm_banner("Delete file", "Budget.xlsx")
    question = window._confirm_overlay
    assert question.title.text() == "Delete file?"
    press_beside(question)
    assert question.isVisible() and not answers, "a press beside it is no answer"
    press(QApplication.focusWidget(), Qt.Key.Key_Return)
    assert answers == [False], "Enter without reading must not allow anything"
    window._show_confirm_banner("Delete file", "Budget.xlsx")
    window._escape()
    assert answers == [False, False] and window._confirm_overlay is None
    window._show_confirm_banner("Delete file", "Budget.xlsx")
    button(window._confirm_overlay, "Allow").click()
    assert answers == [False, False, True] and not open_sheets(window.centralWidget())


# ── Name, voice and colour ───────────────────────────────────────────────────

def test_a_colour_is_only_tried_out_until_it_is_saved(window, settings, restore_theme):
    before = theme.C.PRI
    window._open_customize()
    sheet = top(window)
    sheet.code.setText("")
    for letter in "#ff8800":
        press(sheet.code, Qt.Key.Key_unknown, letter)
    tried = theme.C.PRI
    assert tried != before and abs(QColor(tried).hsvHue() - QColor("#ff8800").hsvHue()) < 4
    window._escape()
    assert theme.C.PRI == before and "ui_color" not in settings.read()

    window._open_customize()
    sheet = top(window)
    press(sheet.wheel, Qt.Key.Key_Left)
    assert sheet.code.text() != theme.DEFAULT_UI_COLOR and theme.C.PRI != before
    sheet.name.setText("Nova")
    sheet.voices.button(2).click()
    changed = []
    window.on_voice_change = lambda: changed.append(settings.read()["voice_name"])
    button(sheet, "Save").click()
    saved = settings.read()
    assert saved["ui_color"] == sheet.code.text() and changed == ["Kore"]
    assert window._title_lbl.text() == "Nova" and theme.C.PRI != before


def test_the_colour_survives_the_theme_and_keeps_words_readable(app, restore_theme):
    def contrast(one, other):
        light = [theme._luminance(*QColor(colour).getRgbF()[:3]) + .05 for colour in (one, other)]
        return max(light) / min(light)
    for mode, ground in (("Dark", "dark"), ("Light", "light")):
        theme.set_theme(mode)
        for hue in range(0, 360, 24):
            assert theme.apply_ui_accent(QColor.fromHsv(hue, 255, 255).name())
            assert (theme._luminance(*QColor(theme.C.BG).getRgbF()[:3]) > .5) == (ground == "light")
            for words in (theme.C.TEXT, theme.C.TEXT_DIM, theme.C.PRI):
                assert contrast(words, theme.C.PANEL) >= 4.5, (mode, hue)
    theme.apply_ui_accent("#22cc55")
    green = QColor(theme.C.PRI).hsvHue()
    theme.set_theme("Dark")
    assert abs(QColor(theme.C.PRI).hsvHue() - green) < 4, "the colour stays with another theme"
    assert not theme.apply_ui_accent("green") and not theme.apply_ui_accent("")


# ── Microphone and speakers ──────────────────────────────────────────────────

def test_audio_is_reconnected_only_after_a_real_change(window, settings, monkeypatch):
    import widgets.audio_sheet as audio
    settings.path.write_text(json.dumps(settings.read() | {"input_device": "Old headset"}))
    monkeypatch.setattr(audio, "list_devices", lambda kind, nonblocking: [f"{kind} one", f"{kind} two"])
    ready = []
    monkeypatch.setattr(audio, "devices_ready", lambda: bool(ready))
    again = []
    window.on_audio_device_change = lambda: again.append(1)
    window._open_audio_devices()
    sheet = top(window)
    assert sheet.microphone.currentText() == "Old headset (not connected)", "the choice waits for the headset"
    sheet.speakers.setCurrentIndex(sheet.speakers.findData("output two"))
    ready.append(1)
    QApplication.processEvents()
    sheet._list()  # as the timer does when the devices are known
    assert sheet.speakers.currentData() == "output two", "a choice made in the meantime stays"
    sheet.speakers.setCurrentIndex(0)
    button(sheet, "Save").click()
    assert not again and settings.read()["input_device"] == "Old headset"

    window._open_audio_devices()
    sheet = top(window)
    before = sheet.mode_hint.text()
    sheet.mode.setCurrentIndex(sheet.mode.findData("offline"))
    assert sheet.mode_hint.text() != before
    button(sheet, "Save").click()
    assert again == [1] and settings.read()["voice_mode"] == "offline"


# ── Offline voice and models ─────────────────────────────────────────────────

def installed(settings, key):
    folder = settings.models.get_model_path(key)
    meta = settings.models.MODELS_METADATA[key]
    for name in (meta["verify_subpath"], meta["fallback_verify"]):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b"x")


def test_the_chosen_speech_model_is_the_one_that_is_used(window, settings, monkeypatch):
    import widgets.models_sheet as models
    from memory.config_manager import get_offline_stt_backend, get_offline_stt_model, save_offline_stt_backend
    monkeypatch.setattr(models, "find_spec", lambda name: True)
    for key in ("vosk-small-en", "whisper-base"):
        installed(settings, key)
    save_offline_stt_backend("vosk")
    restarted = []
    window.on_audio_device_change = lambda: restarted.append(1)
    sheet = window._open_offline_models()
    cards = sheet._model_cards
    assert cards["vosk-small-en"]["status_lbl"].text() == "In use"
    assert cards["vosk-small-en"]["use_btn"].isHidden() and cards["whisper-tiny"]["use_btn"].isHidden()
    cards["whisper-base"]["use_btn"].click()
    assert (get_offline_stt_model(), get_offline_stt_backend()) == ("whisper-base", "whisper")
    assert cards["whisper-base"]["status_lbl"].text() == "In use"
    assert cards["vosk-small-en"]["status_lbl"].text() == "Downloaded"
    assert not restarted, "Gemini's voice does not depend on it"
    window._apply_mode("OFFLINE")
    cards["vosk-small-en"]["use_btn"].click()
    assert restarted == [1] and get_offline_stt_model() == "vosk-small-en"


def test_a_model_that_cannot_run_here_is_not_offered(window, settings, monkeypatch):
    import widgets.models_sheet as models
    monkeypatch.setattr(models, "find_spec", lambda name: None if name == "faster_whisper" else True)
    cards = window._open_offline_models()._model_cards
    assert cards["vosk-small-en"]["action_btn"].isEnabled() and cards["vosk-small-en"]["p_lbl"].isHidden()
    assert not cards["whisper-tiny"]["action_btn"].isEnabled()
    assert "faster-whisper" in cards["whisper-tiny"]["p_lbl"].text()


def test_a_download_goes_on_without_the_panel_and_is_found_again(window, settings, monkeypatch, wait_for):
    import core.offline_fallback as fallback
    import widgets.models_sheet as models
    from memory.config_manager import get_offline_stt_model, save_offline_stt_backend
    monkeypatch.setattr(models, "find_spec", lambda name: True)
    save_offline_stt_backend("vosk")
    manager, starts, finish = settings.models, [], threading.Event()

    def download(key, progress_cb=None, cancel_token=None):
        starts.append(key)
        progress_cb(10 * 1048576, 75 * 1048576, 13)
        finish.wait(3)
        installed(settings, key)
        return True
    manager.download_model = download
    monkeypatch.setattr(fallback, "ModelManager", lambda *_: manager)
    try:
        sheet = window._open_offline_models()
        sheet._model_cards["whisper-tiny"]["action_btn"].click()
        assert wait_for(lambda: sheet._model_cards["whisper-tiny"]["p_lbl"].text() == "10 of 75 MB")
        window._escape()
        sheet = window._open_offline_models()
        card = sheet._model_cards["whisper-tiny"]
        assert card["action_btn"].text() == "Cancel" and not card["pbar"].isHidden()
        window._escape()
        finish.set()
        assert wait_for(lambda: any("without the internet" in words for _, words, _ in window._log.messages()))
        assert starts == ["whisper-tiny"] and get_offline_stt_model() == "whisper-tiny"
    finally:
        finish.set()
        models._finish_model_downloads()


# ── Memory ───────────────────────────────────────────────────────────────────

def test_a_fact_can_be_forgotten_and_brought_back(window, settings):
    from memory.memory_manager import load_memory, remember
    window._open_memory_panel()
    assert not top(window).facts
    window._escape()
    remember("coffee", "Black, no sugar", "preferences")
    remember("sister_name", "Priya", "relationships")
    window._open_memory_panel()
    sheet = top(window)
    fact = next(fact for fact in sheet.facts if fact.fact["key"] == "coffee")
    assert fact.title.text() == "Coffee" and fact.value.text() == "Black, no sugar"
    assert fact.date.text() == f"{datetime.now().day} {datetime.now():%B}"
    fact.drop.click()
    assert "coffee" not in load_memory()["preferences"] and fact.value.isHidden()
    assert QApplication.focusWidget() is fact.back
    fact.back.click()
    assert load_memory()["preferences"]["coffee"]["value"] == "Black, no sugar" and not fact.value.isHidden()


# ── Plugins ──────────────────────────────────────────────────────────────────

def test_plugins_are_switched_filled_in_and_tested(window, settings, wait_for):
    from memory.config_manager import get_plugin_config
    tested = threading.Event()

    def test_it(values):
        tested.values = values
        tested.set()
        return True, "The lights answer."
    window.get_plugins = lambda: [
        dict(name="home_lights", description="Switches lights. Use it when the user mentions a lamp.", enabled=False,
             valid=True, error="", file="lights.py"),
        dict(name="broken", description="", enabled=True, valid=False, error="It has no run().", file="broken.py")]
    window.get_plugin_settings = lambda: [dict(namespace="home", title="Lights", values={"url": "home.local"}, fields=[
        dict(key="url", label="Address"), dict(key="token", label="Key", type="password"),
        dict(key="room", label="Room", type="choice", options=["Kitchen", "Office"], default="Office"),
        dict(key="dim", label="Dim", type="toggle", default=True)], action=dict(label="Try it", run=test_it))]
    connected = []
    window.on_plugins_changed = lambda: connected.append(settings.read()["plugins_enabled"])
    window._open_plugin_manager()
    window._escape()
    assert not connected, "nothing was changed"

    window._open_plugin_manager()
    sheet = top(window)
    from widgets.ui_kit import Switch
    lights = next(one for one in sheet.findChildren(Switch) if one.text() == "Home lights")
    assert lights.hint == "Switches lights." and "lamp" in lights.toolTip()
    assert any("broken.py" in one.text() and "no run()" in one.text() for one in sheet.findChildren(type(sheet.title)))
    lights.click()
    sheet._editors["home", "token"].setText("secret")
    button(sheet, "Try it").click()
    assert tested.wait(2) and tested.values == dict(url="home.local", token="secret", room="Office", dim=True)
    assert wait_for(lambda: sheet._said["home"].text() == "The lights answer.")
    sheet._editors["home", "url"].setText("other.local")
    button(sheet, "Save").click()
    assert get_plugin_config("home")["url"] == "other.local"
    assert connected == [{"home_lights": True}], "the assistant hears of it once, when the panel closes"


# ── Live control ─────────────────────────────────────────────────────────────

def test_live_control_is_explained_before_it_shares_for_the_first_time(window, monkeypatch, app):
    controls, started = window._agent_controls, []
    monkeypatch.setattr(controls, "start_live", lambda: started.append(True))
    controls.live.click()
    sheet, = open_sheets(window.centralWidget())
    assert app.focusWidget() in (None, sheet.first) and sheet.first.text() == "Cancel"
    sheet.first.click()
    assert not started and not open_sheets(window.centralWidget()) and window.isVisible()

    controls.show_floating()  # started from the live bar, above another app
    window.hide()
    controls.floating.live.click()
    controls.floating.live.click()
    sheet, = open_sheets(window.centralWidget())
    assert window.isVisible() and not started
    button(sheet, "Start live control").click()
    assert started == [True] and not window.isVisible(), "and back to that app"
    controls.live.click()
    assert started == [True, True] and not open_sheets(window.centralWidget()), "it is explained once"


# ── Control from the phone ───────────────────────────────────────────────────

def test_phone_panel_opens_when_ready_and_sees_the_phone_arrive(window, ui, monkeypatch, wait_for):
    import widgets.phone_sheet as phone
    keys = iter([None, *[(f"{how}://10.0.0.5:8000", key, f"{how}://10.0.0.5:8000/login#{key}", "10.0.0.5:8001")
                         for how, key in (("https", "ABC234"), ("http", "DEF567"))]])
    window.on_remote_clicked = lambda: next(keys)
    window._open_remote()
    assert window._phone is None and not open_sheets(window.centralWidget())
    ui.phone_control_ready(lambda message: None)
    assert wait_for(lambda: window._phone is not None)
    sheet = window._phone
    assert sheet.key.text() == "ABC234" and "10.0.0.5:8001" in sheet.address.text()
    assert "warns you once" in sheet.how.text() and sheet.unsafe.isHidden()
    now = phone.time.monotonic()
    monkeypatch.setattr(phone.time, "monotonic", lambda: now + 601)
    sheet._tick()
    assert "expired" in sheet.left.text()
    monkeypatch.undo()
    button(sheet, "New key").click()
    assert sheet.key.text() == "DEF567" and "10:00" in sheet.left.text()
    assert "warns" not in sheet.how.text() and not sheet.unsafe.isHidden(), "without a certificate there is no warning"
    threading.Thread(target=ui.notify_phone_connected).start()  # it comes from the web server's thread
    assert wait_for(lambda: sheet.code.done) and sheet.key.isHidden()
    window._escape()
    assert window._phone is None


# ── A text that was copied ───────────────────────────────────────────────────

def copied(monkeypatch, text, **marks):
    data = QMimeData()
    data.setText(text)
    for mark in marks.values():
        data.setData(mark, b"1")
    monkeypatch.setattr(QApplication, "clipboard", lambda: SimpleNamespace(mimeData=lambda: data))


def test_a_copied_text_is_offered_and_the_request_can_be_seen(window, monkeypatch, wait_for):
    card, asked = window._clipboard_card, []
    window.on_text_command = asked.append
    copied(monkeypatch, "short")
    window._on_clipboard_changed()
    assert not card.isVisible()
    copied(monkeypatch, "Thank you for the numbers. Can we move the call to Thursday, please?")
    window._on_clipboard_changed()
    assert card.isVisible() and card.preview.text().endswith("…”")
    ideas = window._stage.ideas[0].geometry()
    assert not card.geometry().adjusted(0, 8, 0, 0).intersects(ideas), "it leaves the ideas free"
    low = card.geometry().bottom()
    window._stage.dock()
    assert card.geometry().bottom() < low, "and the line, once it lies there"
    button(card, "Summarise").click()
    assert not card.isVisible() and wait_for(lambda: asked)
    assert asked[0].startswith("Summarise this: Thank you") and window._log.messages()[-1][:2] == (YOU, asked[0])


def test_a_copied_password_is_never_shown(window, monkeypatch):
    copied(monkeypatch, "correct horse battery staple",
           mark='application/x-qt-windows-mime;value="ExcludeClipboardContentFromMonitorProcessing"')
    window._on_clipboard_changed()
    assert not window._clipboard_card.isVisible()


def test_the_offer_leaves_by_itself_but_not_under_the_mouse(window, monkeypatch, wait_for):
    card = window._clipboard_card
    card._over.setInterval(30)
    copied(monkeypatch, "A sentence that was copied somewhere else.")
    window._on_clipboard_changed()
    QApplication.sendEvent(card, QEvent(QEvent.Type.Leave))
    assert wait_for(lambda: not card.isVisible(), 1)
    window._open_memory_panel()
    window._on_clipboard_changed()
    assert not card.isVisible(), "not while something else is asked"


# ── The key can be changed later ─────────────────────────────────────────────

def test_gemini_key_can_be_changed_but_not_be_missing(settings, app):
    from widgets.ai_provider_dialog import ProviderDialog
    dialog = ProviderDialog()
    dialog.rows["gemini"].setChecked(True)
    dialog.save()
    assert settings.read()["gemini_api_key"] == "first-key", "an empty field keeps the stored key"
    dialog = ProviderDialog()
    dialog.fields["gemini_api_key"].setText("other-key")
    dialog.save()
    assert secret_store.reveal(settings.read()["gemini_api_key"]) == "other-key"
    settings.path.write_text(json.dumps({"os_system": "windows", "ai_provider": "claude"}))
    dialog = ProviderDialog()
    assert dialog.focusWidget() is dialog.rows["claude"], "only the chosen one is highlighted"
    dialog.rows["gemini"].setChecked(True)
    dialog.save()
    assert settings.read()["ai_provider"] == "claude" and "key" in dialog.error.text()
