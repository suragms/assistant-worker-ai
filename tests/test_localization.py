"""The translation layer: lookup, fallback, parameters, plurals, persistence and completeness."""
import json
import string

import pytest

from core import i18n


@pytest.fixture(autouse=True)
def english():
    i18n.set_language("en", save=False)
    yield
    i18n.set_language("en", save=False)


def test_english_is_the_default_and_passes_through():
    assert i18n.language() == "en" and i18n.tr("Settings") == "Settings"


def test_malayalam_is_looked_up_and_english_is_the_fallback():
    i18n.set_language("ml", save=False)
    assert i18n.tr("Settings") == "ക്രമീകരണങ്ങൾ"
    assert i18n.tr("A sentence nobody wrote") == "A sentence nobody wrote"
    assert "A sentence nobody wrote" in i18n.missing()


def test_parameters_are_filled_in_and_found_again_in_composed_text():
    i18n.set_language("ml", save=False)
    assert "a.pdf" in i18n.tr("Saved: {path}", path="a.pdf")
    # Text the app had already composed in English is recognised by its shape.
    said = i18n.translate("Saved: C:\\reports\\a.pdf")
    assert said != "Saved: C:\\reports\\a.pdf" and "C:\\reports\\a.pdf" in said


def test_plurals():
    assert i18n.ntr("{count} open task", "{count} open tasks", 1) == "1 open task"
    assert i18n.ntr("{count} open task", "{count} open tasks", 3) == "3 open tasks"
    i18n.set_language("ml", save=False)
    assert "3" in i18n.ntr("{count} open task", "{count} open tasks", 3)


def test_the_choice_is_kept_between_sessions():
    i18n.set_language("ml")
    i18n.set_language("en", save=False)
    assert i18n.load() == "ml"


def test_an_unknown_language_is_refused():
    with pytest.raises(ValueError):
        i18n.set_language("fr")


def test_listeners_hear_a_change():
    heard = []
    i18n.subscribe(heard.append)
    i18n.set_language("ml", save=False)
    i18n.unsubscribe(heard.append)
    assert heard == ["ml"]


def _fields(text):
    return sorted(f for _, f, _, _ in string.Formatter().parse(text) if f is not None)


def test_both_catalogs_have_the_same_keys_and_the_same_parameters():
    en, ml = (json.loads((i18n.FOLDER / f"{code}.json").read_text(encoding="utf-8")) for code in ("en", "ml"))
    assert set(en) == set(ml), sorted(set(en) ^ set(ml))[:20]
    for key, text in ml.items():
        assert text.strip(), key
        assert _fields(key) == _fields(text), key


def test_every_sentence_the_interface_can_show_is_translated():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "extract_strings", Path(__file__).resolve().parents[1] / "scripts" / "extract_strings.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    catalog = json.loads((i18n.FOLDER / "ml.json").read_text(encoding="utf-8"))
    missing = sorted(set(module.every()) - set(catalog))
    assert not missing, f"{len(missing)} without Malayalam, for example {missing[:10]}"


def test_permission_questions_with_fixed_titles_are_translated():
    """What is being approved must be readable: every title written out in the code has Malayalam."""
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    catalog = json.loads((i18n.FOLDER / "ml.json").read_text(encoding="utf-8"))
    missing = []
    for path in [*root.glob("core/**/*.py"), *root.glob("actions/*.py")]:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and ast.unparse(node.func) == "confirm.request" and len(node.args) > 1
                    and isinstance(node.args[1], ast.Constant) and node.args[1].value not in catalog):
                missing.append((path.name, node.args[1].value))
    assert not missing


def test_a_question_with_details_is_translated_and_keeps_them():
    i18n.set_language("ml", save=False)
    said = i18n.translate("C:\\shop\n\npytest -q\n\nThis runs the project's own code.")
    assert said.startswith("C:\\shop\n\npytest -q\n\n") and "This runs" not in said
    assert i18n.translate("Delete file") != "Delete file"
    asked = i18n.translate("Delete everything about you?")
    assert asked.endswith("?") and "everything" not in asked
    i18n.set_language("en", save=False)
