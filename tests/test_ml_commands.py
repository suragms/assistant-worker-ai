"""Malayalam commands for the local matcher, and what must not trigger one."""
import pytest

from core import ml_commands


@pytest.mark.parametrize("said, command", [
    ("ശബ്ദം കൂട്ടൂ", "volume up"), ("ശബ്ദം കുറയ്ക്കൂ.", "volume down"), ("വോളിയം 40 ആക്കൂ", "set volume to 40"),
    ("നിർത്തൂ", "stop"), ("ഡൗൺലോഡ്സ് തുറക്കൂ", "open downloads"), ("ഡൗൺലോഡ്‌സ് തുറക്കുക", "open downloads"),
    ("കമ്പ്യൂട്ടർ ഷട്ട് ഡൗൺ ചെയ്യൂ", "shut down computer"), ("ഇപ്പോൾ സമയം എത്രയായി?", "what time is it"),
    ("ഇന്നത്തെ എന്റെ പരിപാടി എന്താണ്?", "what's my day"), ("എന്റെ ടാസ്കുകൾ കാണിക്കൂ", "show my tasks"),
    ("പാൽ എന്റെ ലിസ്റ്റിൽ ചേർക്കൂ", "add പാൽ to my list"),
    ("ഇമെയിൽ എന്ന പതിവ് പ്രവർത്തിപ്പിക്കുക", "run routine ഇമെയിൽ"), ("തുറക്കുക chrome", "open chrome"),
    ("കുറിപ്പ് എഴുതൂ: നാളെ bill അടയ്ക്കണം", "take a note: നാളെ bill അടയ്ക്കണം"),
])
def test_a_clear_sentence_becomes_the_english_command(said, command):
    assert ml_commands.to_english(said) == command


@pytest.mark.parametrize("said", [
    "volume up", "", "എന്റെ GitHub repository പരിശോധിച്ച് bugs കണ്ടെത്തൂ.",
    "കമ്പ്യൂട്ടർ ഷട്ട് ഡൗൺ ചെയ്യരുത്", "കമ്പ്യൂട്ടർ ഷട്ട്ഡൗൺ ചെയ്യുന്നത് എങ്ങനെ", "ശബ്ദം കൂട്ടരുത്",
])
def test_other_sentences_are_left_for_the_assistant(said):
    assert ml_commands.to_english(said) == ""


def test_planner_understands_what_comes_out():
    from core import planner_commands
    assert planner_commands.matches(ml_commands.to_english("പാൽ എന്റെ ലിസ്റ്റിൽ ചേർക്കൂ")) == ("add_task", "പാൽ")
    assert planner_commands.matches(ml_commands.to_english("ഇന്നത്തെ പരിപാടി"))[0] == "briefing"


def test_offline_vosk_refuses_malayalam_instead_of_guessing_english(monkeypatch, tmp_path):
    import sys
    import types

    from core import languages, offline_voice, safe_store
    from memory import config_manager

    monkeypatch.setitem(sys.modules, "sounddevice", types.ModuleType("sounddevice"))
    monkeypatch.setattr(config_manager, "get_offline_stt_backend", lambda: "vosk")
    monkeypatch.setattr(languages, "resolved", lambda *_: "ml")
    said = []

    def note(words):
        said.append(words)
        voice._stop.set()  # the error path then leaves instead of waiting for things to say

    manager = types.SimpleNamespace(release_tts=lambda: None)
    voice = offline_voice.OfflineVoiceService(manager, said.append, note, lambda: True)
    voice._run()
    assert "only understands English" in said[-1] and voice.recognizer is None
