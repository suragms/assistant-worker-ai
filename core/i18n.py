"""English and Malayalam for everything the app says.

The English sentence is the key, so code reads as before and anything not yet translated falls back
to English. `localization/ml.json` holds the Malayalam; `en.json` lists the same keys, which a test
compares. A key with `{name}` fields also matches text already composed in English, such as
"Saved: report.pdf", so the window can translate what other modules built.
"""
from __future__ import annotations

import json
import re
import string
import weakref

from core import safe_store
from core.paths import BUNDLE_DIR, CONFIG_FILE

LANGUAGES = {"en": "English", "ml": "മലയാളം"}
FOLDER = BUNDLE_DIR / "localization"
SETTINGS = CONFIG_FILE

_language = "en"
_catalogs: dict = {}
_patterns: dict = {}
_missing: set = set()
_listeners: list = []


def language() -> str:
    return _language


def _catalog(code: str) -> dict:
    if code not in _catalogs:
        try:
            _catalogs[code] = json.loads((FOLDER / f"{code}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _catalogs[code] = {}  # a damaged file leaves English, which always works
    return _catalogs[code]


def _shapes(code: str) -> list:
    """(pattern, translation) for keys with fields, the most specific first."""
    if code not in _patterns:
        found = []
        for key, text in _catalog(code).items():
            if "{" not in key:
                continue
            parts, fixed = [], 0
            for literal, field, _, _ in string.Formatter().parse(key):
                parts.append(re.escape(literal))
                fixed += len(literal.strip())
                if field is not None:
                    parts.append(f"(?P<{field}>.+?)")
            if fixed >= 3:  # "{a}: {b}" would swallow anything with a colon
                found.append((fixed, re.compile("".join(parts), re.DOTALL), text))
        _patterns[code] = [(p, t) for _, p, t in sorted(found, key=lambda f: -f[0])]
    return _patterns[code]


def translate(text: str) -> str:
    """`text` in the chosen language: an exact key, else a composed sentence, else unchanged."""
    if _language == "en" or not text:
        return text
    catalog = _catalog(_language)
    if text in catalog:
        return catalog[text]
    stripped = text.strip()
    if stripped in catalog:
        return text.replace(stripped, catalog[stripped])
    # A question sheet adds "?" to its title; the whole sentence must win over a looser pattern
    if text.endswith("?") and text[:-1] in catalog:
        return catalog[text[:-1]] + "?"
    for pattern, translation in _shapes(_language):
        if found := pattern.fullmatch(text):
            return translation.format(**{k: catalog.get(v, v) for k, v in found.groupdict().items()})
    if any(c.isascii() and c.isalpha() for c in text):
        _missing.add(text)
    return text


def tr(text: str, **values) -> str:
    """For text put together in code: `tr("Saved: {path}", path=p)`."""
    if not values:
        return translate(text)
    said = _catalog(_language).get(text, text) if _language != "en" else text
    return said.format(**values)


def ntr(one: str, many: str, count: int, **values) -> str:
    return tr(one if count == 1 else many, count=count, **values)


def missing() -> set:
    """What was asked for in Malayalam and had no translation, for tests and diagnostics."""
    return set(_missing)


def load() -> str:
    """The saved choice; English when there is none."""
    code = safe_store.read_json(SETTINGS, {}).get("language", "en")
    set_language(code if code in LANGUAGES else "en", save=False)
    return _language


def set_language(code: str, save: bool = True) -> None:
    global _language
    if code not in LANGUAGES:
        raise ValueError(f"Unsupported language: {code}")
    changed, _language = code != _language, code
    if save:
        safe_store.update_json(SETTINGS, lambda config: config.update(language=code))
    if changed:
        for ref in list(_listeners):
            listener = ref()
            if listener is None:
                _listeners.remove(ref)
                continue
            try:
                listener(code)
            except RuntimeError:  # its widget has been destroyed
                _listeners.remove(ref)
            except Exception as error:  # one screen failing to redraw must not stop the others
                print(f"[Language] {type(error).__name__}: {error}")


def subscribe(listener) -> None:
    """Told the new code after a change. A method is held weakly, so subscribing keeps no window alive."""
    bound = getattr(listener, "__self__", None) is not None and hasattr(listener, "__func__")
    _listeners.append(weakref.WeakMethod(listener) if bound else (lambda: listener))


def unsubscribe(listener) -> None:
    _listeners[:] = [ref for ref in _listeners if ref() not in (None, listener)]
