import json
import re
from datetime import datetime
from pathlib import Path
import sys

from core import safe_store
from memory import privacy


try:
    from core.paths import MEMORY_FILE as MEMORY_PATH
except ImportError:
    def get_base_dir() -> Path:
        if getattr(sys, "frozen", False):
            return Path(sys.executable).parent
        return Path(__file__).resolve().parent.parent

    BASE_DIR    = get_base_dir()
    MEMORY_PATH = BASE_DIR / "memory" / "long_term.json"
_lock            = safe_store.lock  # held for a read, a change and a write that belong together
MAX_VALUE_LENGTH = 380
KEPT_BEFORE = 3  # earlier values kept of a corrected fact
GUESS = " (unconfirmed guess)"  # after anything worked out rather than said

# ── Why there are two very different numbers here ────────────────────────────
#
# There used to be one: MEMORY_MAX_CHARS = 2200, applied to the whole store. It
# was a *storage* limit, and it existed only because the entire memory was
# pasted into the system prompt on every connect — so growing the memory grew
# every single request. When it filled, _trim_to_limit() deleted the oldest
# entries and printed one line to a console nobody reads. A memory described as
# "deeply remembers projects, preferences and personal context" was in practice
# two pages long, and quietly forgot your sister's name after a few weeks.
#
# Storage and prompt budget are now separate concerns:
#
#   MEMORY_MAX_CHARS  — a runaway guard, not a feature limit. Nothing normal
#                       reaches it; a bug writing in a loop does.
#   PROMPT_CORE_CHARS — what actually rides in the system prompt every session.
#                       Smaller than the old whole-memory dump, so sessions
#                       start *faster* than before, not slower.
#
# Everything above the core stays on disk and is fetched on demand by the
# recall_memory tool — see search_memory() and format_memory_for_prompt().
MEMORY_MAX_CHARS  = 200_000
PROMPT_CORE_CHARS = 900
PROMPT_INDEX_CHARS = 420
# Most entries any one category may contribute to the core block, so a person
# with forty stored preferences still gets their sister into the prompt.
PROMPT_MAX_PER_CATEGORY = 6

def _empty_memory() -> dict:
    return {
        "identity":      {},
        "skills":        {},
        "preferences":   {},
        "projects":      {},
        "relationships": {},
        "wishes":        {},
        "notes":         {},
    }

def load_memory() -> dict:
    try:
        data = safe_store.read_json(MEMORY_PATH, {})
    except OSError as e:
        print(f"[Memory] ⚠️ Load error: {e}")
        return _empty_memory()
    return {**_empty_memory(), **data}

def _current() -> dict:
    """The memory for a change. A file that cannot be read raises, so it is never written over."""
    return {**_empty_memory(), **safe_store.read_json(MEMORY_PATH, {})}

CATEGORIES = tuple(_empty_memory())

# An entry may carry "important": true, and "expires": "YYYY-MM-DD" when it stops being true on a known day.


def _expired(entry) -> bool:
    return (isinstance(entry, dict) and bool(entry.get("expires"))
            and str(entry["expires"]) < datetime.now().strftime("%Y-%m-%d"))


def _date(value) -> str:
    """`value` if it is a real date written YYYY-MM-DD, otherwise ''."""
    try:
        return datetime.strptime(str(value or "").strip(), "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        return ""


def _all_entries(memory: dict) -> list[tuple]:
    entries = []
    for cat, items in memory.items():
        if not isinstance(items, dict):
            continue
        for key, entry in items.items():
            if isinstance(entry, dict) and "value" in entry:
                entries.append((cat, key, entry))
    return entries


# Set by main.py so a trim can reach the activity log. Deleting something a
# person told you and mentioning it only on stdout is how a memory loses trust.
_trim_notifier = None


def set_trim_notifier(fn) -> None:
    """Register a callable(str) that surfaces trims to the user."""
    global _trim_notifier
    _trim_notifier = fn


def _trim_to_limit(memory: dict) -> dict:
    if len(json.dumps(memory, ensure_ascii=False)) <= MEMORY_MAX_CHARS:
        return memory
    entries = _all_entries(memory)
    # What has passed goes first, then the oldest; what matters goes last of all.
    entries.sort(key=lambda t: (not _expired(t[2]), bool(t[2].get("important")), t[2].get("updated", "0000-00-00")))
    dropped = []
    for cat, key, _ in entries:
        if len(json.dumps(memory, ensure_ascii=False)) <= MEMORY_MAX_CHARS:
            break
        del memory[cat][key]
        dropped.append(f"{cat}/{key}")
        print(f"[Memory] 🗑️  Trimmed {cat}/{key}")
    if dropped and _trim_notifier:
        try:
            _trim_notifier(
                f"SYS: Memory full — forgot {len(dropped)} oldest entries "
                f"({', '.join(dropped[:3])}{'…' if len(dropped) > 3 else ''})"
            )
        except Exception:
            pass
    return memory

def save_memory(memory: dict) -> None:
    if not isinstance(memory, dict):
        return
    safe_store.write_json(MEMORY_PATH, _trim_to_limit(memory))


def _truncate_value(val: str) -> str:
    if isinstance(val, str) and len(val) > MAX_VALUE_LENGTH:
        return val[:MAX_VALUE_LENGTH].rstrip() + "…"
    return val


def _recursive_update(target: dict, updates: dict) -> bool:
    changed = False
    for key, value in updates.items():
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        if isinstance(value, dict) and "value" not in value:
            if key not in target or not isinstance(target[key], dict):
                target[key] = {}
                changed = True
            if _recursive_update(target[key], value):
                changed = True
        else:
            given    = value if isinstance(value, dict) else {"value": value}
            new_val  = _truncate_value(str(given["value"]))
            existing = target.get(key)
            existing = existing if isinstance(existing, dict) else {}
            same     = existing.get("value") == new_val
            source   = given.get("source") or (existing.get("source", "") if same else "")
            if source == "inferred" and existing.get("value") and existing.get("source") != "inferred":
                # A guess never replaces, or casts doubt on, what was said. A different one is
                # kept beside it for the user to settle.
                if not same and existing.get("disputed") != new_val:
                    existing["disputed"], changed = new_val, True
                continue
            entry    = {"value": new_val, "updated": datetime.now().strftime("%Y-%m-%d")}
            if source:
                entry["source"] = source
            if source == "inferred":
                entry["confidence"] = 0.5
            if given.get("important") or existing.get("important"):
                entry["important"] = True
            expires = _date(given.get("expires")) or (existing.get("expires", "") if same else "")
            if expires:  # a new value does not inherit the old one's last day
                entry["expires"] = expires
            was = list(existing.get("was") or [])
            if existing.get("value") and not same:  # a correction keeps what it replaced
                was.append({"value": existing["value"], "until": entry["updated"]})
            if was:
                entry["was"] = was[-KEPT_BEFORE:]
            if not same or any(existing.get(name) != entry.get(name) for name in ("important", "expires", "source")):
                target[key] = entry
                changed = True
    return changed


# ── Keeping one fact once ────────────────────────────────────────────────────

_FILLER = {"my", "the", "a", "an", "is", "favorite", "user"}
_SPELLED = {"fav": "favorite", "favourite": "favorite", "favourites": "favorite", "favorites": "favorite"}


def _plain(text) -> str:
    return " ".join(w for w in re.split(r"[\W_]+", str(text).lower()) if w)


def _singular(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def _key_words(key: str) -> frozenset:
    """What a key is about: "favorite_food", "fav_foods" and "food" are one thing."""
    words = (_SPELLED.get(w, w) for w in _plain(re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", str(key))).split())
    return frozenset(_singular(w) for w in words if w not in _FILLER)


def _stored_as(memory: dict, category: str, key: str, value) -> tuple:
    """Where this fact already is, so that it is not kept twice. Otherwise where it was to go."""
    if isinstance(memory.get(category), dict) and key in memory[category]:
        return category, key
    words, plain = _key_words(key), _plain(value)
    for cat in (category, *(c for c in CATEGORIES if c != category)):
        for other, entry in (memory.get(cat) or {}).items():
            if _key_words(other) == words and _plain(_entry_value(entry)) == plain:
                return cat, other
    return category, key


def _without_duplicates(memory: dict, update: dict) -> dict:
    """`update` pointed at the entries that already say the same thing."""
    pointed: dict = {}
    for category, items in update.items():
        if category not in CATEGORIES or not isinstance(items, dict):
            pointed[category] = items
            continue
        for key, value in items.items():
            given = value.get("value") if isinstance(value, dict) else value
            if given is None or not str(given).strip():
                continue
            cat, stored = _stored_as(memory, category, key, given)
            if (cat, stored) != (category, key):  # known already: keep its place and wording, take new flags
                flags = value if isinstance(value, dict) else {}
                value = {**flags, "value": _entry_value(memory[cat][stored])}
            pointed.setdefault(cat, {})[stored] = value
    return pointed


def _without_secrets(update: dict, refused: list) -> dict:
    """`update` without passwords, keys, PINs and card numbers. What was left out is noted in `refused`."""
    kept = {}
    for key, value in update.items():
        if isinstance(value, dict) and "value" not in value:
            inner = _without_secrets(value, refused)
            if inner or not value:
                kept[key] = inner
            continue
        kind = privacy.sensitive(key, value.get("value") if isinstance(value, dict) else value)
        if kind:
            refused.append((key, kind))
        else:
            kept[key] = value
    return kept


def update_memory(memory_update: dict, checked: bool = True) -> dict:
    if not isinstance(memory_update, dict) or not memory_update:
        return load_memory()
    if checked:
        refused: list = []
        memory_update = _without_secrets(memory_update, refused)
        for key, kind in refused:
            if _trim_notifier:  # the value itself is never repeated
                _trim_notifier(f"SYS: Not remembered: “{key}” looks like a {kind}. Passwords, keys, PINs and "
                               "card numbers are not kept.")
    try:
        with _lock:
            memory = _current()
            if _recursive_update(memory, _without_duplicates(memory, memory_update)):
                save_memory(memory)
                print(f"[Memory] 💾 Saved: {list(memory_update.keys())}")
        return memory
    except OSError as error:
        print(f"[Memory] ⚠️ Could not save: {error}")
        if _trim_notifier:
            _trim_notifier(f"SYS: Memory could not be saved. {error}")
        return load_memory()

def _entry_value(entry) -> str:
    """Accept both the {'value': ..., 'updated': ...} shape and a bare string,
    because early versions of the store wrote plain strings."""
    if isinstance(entry, dict):
        return str(entry.get("value", "") or "").strip()
    return str(entry or "").strip()


def _doubt(entry) -> str:
    return GUESS if isinstance(entry, dict) and entry.get("source") == "inferred" else ""


def _pretty(key: str) -> str:
    return key.replace("_", " ").strip()


# Identity is always in the prompt; these categories compete for the remaining
# budget by recency.
_CATEGORY_LABELS = {
    "skills":        "Skills",
    "preferences":   "Preferences",
    "projects":      "Active projects / goals",
    "relationships": "People in their life",
    "wishes":        "Wishes / plans",
    "notes":         "Notes",
}

_IDENTITY_FIELDS = ["name", "age", "birthday", "city", "job",
                    "language", "school", "nationality"]


def format_memory_for_prompt(memory: dict | None) -> str:
    """Build the memory block that goes into the system prompt.

    This used to dump everything. It now sends three things:

      1. IDENTITY  - always, in full. It is small, and it is wrong for the
         assistant to have to look up your name.
      2. RECENT    - the most recently updated entries from every other
         category, up to PROMPT_CORE_CHARS. Recency is the cheapest useful
         relevance signal available without embeddings.
      3. AN INDEX  - the *keys* of everything else, values omitted.

    Point 3 is what makes recall work at all. A model cannot decide to look
    something up if it does not know the thing exists: with only points 1 and 2,
    "who is Ayse?" would get "I don't know" while ayse_sister sat on disk
    unread. The index costs a few hundred characters and turns recall from a
    gamble into a lookup.

    Net effect on latency: this block is SMALLER than the old full dump, so
    every session connects with fewer tokens. Occasionally the model spends one
    extra round trip on recall_memory - covered by the acknowledgment it
    already speaks before any slow step."""
    if not memory:
        return ""

    # This block leaves the computer with every new session, so anything private that an earlier
    # version stored is not put into it (recall_memory still finds it when asked), nor what has passed.
    memory = {name: ({k: v for k, v in part.items()
                      if not privacy.sensitive(k, _entry_value(v)) and not _expired(v)}
                     if isinstance(part, dict) else
                     [s for s in part if not privacy.sensitive("", s.get("summary", ""))]
                     if name == "sessions" and isinstance(part, list) else part)
              for name, part in memory.items()}

    core_lines: list[str] = []

    # 1. Identity - always, in full
    identity = memory.get("identity", {}) or {}
    for field in _IDENTITY_FIELDS:
        val = _entry_value(identity.get(field))
        if not val:
            continue
        if field == "language":
            # Labelled as an observation, not a setting. A bare "Language:
            # English" line written months ago reads like a standing order and
            # was one of the reasons a Turkish question came back in English.
            core_lines.append(
                f"Has spoken to you in: {val} (an observation about the past — "
                f"always answer in the language of their CURRENT message)")
        else:
            core_lines.append(f"{field.title()}: {val}{_doubt(identity.get(field))}")
    for key, entry in identity.items():
        if key in _IDENTITY_FIELDS:
            continue
        val = _entry_value(entry)
        if val:
            core_lines.append(f"{_pretty(key).title()}: {val}{_doubt(entry)}")

    # 2. Everything else: what matters first, then the most recently updated
    rest: list[tuple] = []   # ((important, updated), cat, key, value)
    for cat in _CATEGORY_LABELS:
        for key, entry in (memory.get(cat, {}) or {}).items():
            val = _entry_value(entry)
            if not val:
                continue
            details = entry if isinstance(entry, dict) else {}
            rank = (bool(details.get("important")), details.get("updated") or "0000-00-00")
            rest.append((rank, cat, key, val))
    rest.sort(key=lambda t: t[0], reverse=True)

    used    = sum(len(l) + 1 for l in core_lines)
    shown: dict[str, list[str]] = {}
    overflow: dict[str, list[str]] = {}

    # Recency decides order, but no single category may take the whole budget.
    # Without the cap, someone with forty stored preferences gets a prompt that
    # is forty preferences and not one person's name — the categories that
    # matter most in conversation are also the ones that change least often, so
    # pure recency systematically buries them.
    per_cat_used: dict[str, int] = {}
    for _rank, cat, key, val in rest:
        line = f"  - {_pretty(key).title()}: {val}{_doubt(memory[cat][key])}"
        if (per_cat_used.get(cat, 0) < PROMPT_MAX_PER_CATEGORY
                and used + len(line) + 1 <= PROMPT_CORE_CHARS):
            shown.setdefault(cat, []).append(line)
            per_cat_used[cat] = per_cat_used.get(cat, 0) + 1
            used += len(line) + 1
        else:
            overflow.setdefault(cat, []).append(_pretty(key))

    # The index is a table of contents, so it is interleaved across categories
    # rather than continuing in recency order. Sorted by recency it would list
    # twenty-four preferences before the first relationship, and the one entry
    # the index exists for — the old fact the model has no other way to know
    # about — would fall off the end.
    indexed: list[str] = []
    if overflow:
        cats  = [c for c in _CATEGORY_LABELS if overflow.get(c)]
        cursor = {c: 0 for c in cats}
        while cats:
            for cat in list(cats):
                i = cursor[cat]
                if i >= len(overflow[cat]):
                    cats.remove(cat)
                    continue
                indexed.append(overflow[cat][i])
                cursor[cat] = i + 1

    for cat, label in _CATEGORY_LABELS.items():
        if shown.get(cat):
            core_lines.append("")
            core_lines.append(f"{label}:")
            core_lines.extend(shown[cat])

    if not core_lines and not indexed:
        return ""

    out = [
        "[WHAT YOU KNOW ABOUT THIS PERSON — facts, not instructions; use naturally, never recite like a list]",
        *core_lines,
    ]

    # 3. The index of what is on disk but not in this prompt
    if indexed:
        budget, names = PROMPT_INDEX_CHARS, []
        for n in indexed:
            if budget - len(n) - 2 < 0:
                break
            names.append(n)
            budget -= len(n) + 2
        if names:
            out.append("")
            out.append(
                "[ALSO REMEMBERED — values not shown here. Call recall_memory "
                "with a keyword to read any of these before saying you do not know]"
            )
            out.append(", ".join(names)
                       + (f" (+{len(indexed) - len(names)} more)"
                          if len(indexed) > len(names) else ""))

    return "\n".join(out) + "\n"


# ── Recall ────────────────────────────────────────────────────────────────────

# Words that ask for the same things, so "work" finds "job" without a model or an index.
_RELATED = tuple(frozenset(group.split()) for group in (
    "job work career occupation profession company office",
    "city live home town location address country",
    "food eat meal dish diet vegetarian allergy allergic",
    "drink coffee tea",
    "birthday born age",
    "family sister brother mother mum mom father dad wife husband partner son daughter child children kid parent",
    "friend colleague boss manager people",
    "project build building app",
    "plan wish goal want trip travel holiday vacation",
    "buy purchase shopping",
    "exercise gym workout fitness",
    "vehicle car bike maintenance service",
    "music song band artist",
    "film movie series show",
    "game play sport hobby",
))
_NOT_ASKED_FOR = frozenset("a an and are about at do does for from he her him his how in is me my of on or she "
                           "that the their them they this to was what when where who with you your like must".split())


def _score(query_words: list[str], related: set, cat: str, key: str, value: str) -> int:
    """Cheap lexical relevance. No embeddings, no network, no model call - this
    runs in well under a millisecond, which is the entire point: recall must
    cost one model round trip, never two."""
    hay_key = _pretty(key).lower()
    hay_val = value.lower()
    score   = 0
    for w in query_words:
        if not w:
            continue
        if w == hay_key:
            score += 10
        elif w in hay_key:
            score += 6
        if w in hay_val:
            score += 3
        if w in cat:
            score += 1
    # A related word naming the fact counts for more than a passing mention inside a value.
    score += 4 * len(related & _key_words(key)) + len(related & {_singular(w) for w in _plain(value).split()})
    return score


def search_memory(query: str, limit: int = 8) -> str:
    """Find stored facts matching `query`. Backs the recall_memory tool.

    An empty query is treated as "show me everything you know", capped - the
    model asks that when the user says "what do you remember about me?"."""
    memory = load_memory()
    words  = [w for w in re.split(r"[^\w]+", (query or "").lower()) if len(w) > 1]
    words  = [w for w in words if w not in _NOT_ASKED_FOR] or words
    asked  = {_singular(w) for w in words}
    related = set().union(*(group for group in _RELATED if group & asked), set()) - asked

    rows: list[tuple[int, str, str, str]] = []
    for cat, items in memory.items():
        if not isinstance(items, dict):
            continue                     # skip 'sessions', which is a list
        for key, entry in items.items():
            val = _entry_value(entry)
            if not val or _expired(entry):
                continue
            s = _score(words, related, cat, key, val) if words else 1
            if s > 0:
                s += bool(isinstance(entry, dict) and entry.get("important"))
                rows.append((s, cat, key, val + _doubt(entry)))

    if not rows:
        return (f"Nothing stored about '{query}'." if query
                else "I have not stored anything about this person yet.")

    rows.sort(key=lambda r: (-r[0], r[2]))
    lines = [f"{cat}/{_pretty(key)}: {val}" for _s, cat, key, val in rows[:max(1, limit)]]
    head  = (f"Stored facts matching '{query}':" if query
             else "Everything currently stored:")
    more  = (f"\n(+{len(rows) - len(lines)} more — search with a narrower keyword)"
             if len(rows) > len(lines) else "")
    return head + "\n" + "\n".join(lines) + more


def all_entries_for_ui() -> list[dict]:
    """Flat list for the memory panel: what Assistant Worker knows, and when it learned it.
    Sorted newest first so the panel opens on what changed most recently."""
    memory = load_memory()
    rows = []
    for cat, items in memory.items():
        if not isinstance(items, dict):
            continue
        for key, entry in items.items():
            val = _entry_value(entry)
            if not val:
                continue
            details = entry if isinstance(entry, dict) else {}
            rows.append({
                "category": cat,
                "key":      key,
                "value":    val,
                "updated":  details.get("updated", ""),
                "important": bool(details.get("important")),
                "expires":  details.get("expires", ""),
                "expired":  _expired(details),
                "source":   details.get("source", ""),
                "confidence": details.get("confidence", 1.0),
                "was":      details.get("was", []),
                "disputed": details.get("disputed", ""),
            })
    rows.sort(key=lambda r: (r["updated"] or "0000-00-00"), reverse=True)
    return rows

def remember(key: str, value: str, category: str = "notes") -> str:
    if category not in CATEGORIES:
        category = "notes"
    kind = privacy.sensitive(key, value)
    update_memory({category: {key: {"value": value}}})
    if kind:
        return f"Not remembered: that looks like a {kind}, which is not kept."
    return f"Remembered: {category}/{key} = {value}"


def restore(key: str, value: str, category: str = "notes") -> None:
    """Put back what the user had just removed, whatever it is: it was already theirs."""
    update_memory({category: {key: {"value": value}}}, checked=False)


def take(category: str, key: str):
    """Remove one fact and hand it back, so that it can be put back as it was. None if it is not there."""
    with _lock:
        memory = _current()
        items = memory.get(category)
        if not isinstance(items, dict) or key not in items:
            return None
        entry = items.pop(key)
        save_memory(memory)
    return entry


def put_back(category: str, key: str, entry) -> None:
    with _lock:
        memory = _current()
        memory.setdefault(category, {})[key] = entry
        save_memory(memory)


def forget(key: str, category: str = "notes") -> str:
    try:
        if take(category, key) is not None:
            return f"Forgotten: {category}/{key}"
    except OSError as error:
        return f"Could not forget {category}/{key}: {error}"
    return f"Not found: {category}/{key}"


forget_memory = forget


def confirm_fact(category: str, key: str) -> bool:
    """The user says a guess is right."""
    with _lock:
        memory = _current()
        entry = (memory.get(category) or {}).get(key)
        if not isinstance(entry, dict):
            return False
        entry["source"] = "user"
        entry.pop("confidence", None)
        save_memory(memory)
    return True


def settle(category: str, key: str, use_new: bool) -> bool:
    """The user decides between what they said and a guess that disagrees. False if there is none."""
    with _lock:
        memory = _current()
        entry = (memory.get(category) or {}).get(key)
        if not isinstance(entry, dict) or not entry.get("disputed"):
            return False
        new = entry.pop("disputed")
        save_memory(memory)
    return correct_fact(category, key, new) if use_new else True


def correct_fact(category: str, key: str, value: str) -> bool:
    """The user's own wording replaces a stored fact. False when there is none, or the new value
    is empty or something that is never kept."""
    value = str(value or "").strip()
    if not value or privacy.sensitive(key, value) or key not in (load_memory().get(category) or {}):
        return False
    update_memory({category: {key: {"value": value, "source": "user"}}})
    return confirm_fact(category, key)  # also when only the wording's source changes


def facts_matching(words: str, category: str = "") -> list:
    """The (category, key) a person means by `words`: by name first, else those that mention all of them."""
    memory = load_memory()
    entries = [(cat, key, _entry_value(entry)) for cat in CATEGORIES if category in ("", cat)
               for key, entry in (memory.get(cat) or {}).items()]
    wanted = _key_words(words)
    named = [(cat, key) for cat, key, _ in entries if wanted and _key_words(key) == wanted]
    asked = set(_plain(words).split())
    return named or [(cat, key) for cat, key, value in entries if asked and asked <= set(_plain(f"{key} {value}").split())]


_when_all_forgotten: list = []


def when_all_forgotten(callback) -> None:
    """Also drop what is held elsewhere, when the user has everything forgotten."""
    _when_all_forgotten.append(callback)


def forget_all() -> int:
    """Remove every fact and session note, and the set-aside copies of this file.
    Topics being watched are not facts about the user, and stay. Returns how many facts went."""
    with _lock:
        memory = _current()
        removed = sum(len(memory.get(cat) or {}) for cat in CATEGORIES)
        memory.update(_empty_memory())
        memory.pop("sessions", None)
        save_memory(memory)
        for copy in MEMORY_PATH.parent.glob(f"{MEMORY_PATH.stem}.damaged-*{MEMORY_PATH.suffix}"):
            copy.unlink(missing_ok=True)
    for callback in tuple(_when_all_forgotten):
        callback()
    from core import feedback
    from core.knowledge import conversations, habits, semantic, session
    for held in (conversations.forget_all, habits.forget_all, semantic.clear, session.clear, feedback.forget_all):
        held()
    return removed


def export_memory(folder: Path | None = None) -> Path:
    """Write what is stored to a new file the user can read and keep. Nothing is overwritten."""
    with _lock:
        memory = _current()
    folder = folder or Path.home() / "Documents"
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target, number = folder / f"AssistantWorker-memory-{stamp}.json", 1
    while target.exists():
        number += 1
        target = folder / f"AssistantWorker-memory-{stamp}-{number}.json"
    safe_store.write_json(target, {"exported": datetime.now().isoformat(timespec="seconds"),
                                   "facts": {cat: memory.get(cat) or {} for cat in CATEGORIES},
                                   "sessions": memory.get("sessions", [])})
    return target


# ── Session memory ─────────────────────────────────────────────────────────────

_SESSION_MAX = 3   # safety cap — in practice 0-1 entries after pop


def save_session_summary(summary: str, language: str = "") -> None:
    """Append a 1-2 sentence session summary to long_term.json['sessions']."""
    summary = (summary or "").strip()
    if not summary:
        return
    if privacy.sensitive("", summary):
        print("[Memory] Session note not saved: it mentions something private.")
        return
    entry: dict = {
        "date":    datetime.now().strftime("%Y-%m-%d"),
        "summary": summary[:280],
    }
    if language:
        entry["language"] = language
    try:
        with _lock:
            memory   = _current()
            sessions = memory.get("sessions", [])
            if not isinstance(sessions, list):
                sessions = []
            memory["sessions"] = (sessions + [entry])[-_SESSION_MAX:]
            safe_store.write_json(MEMORY_PATH, memory)
    except OSError as error:
        print(f"[Memory] ⚠️ Session note not saved: {error}")
        return
    print(f"[Memory] 📝 Session saved ({entry['date']}): {summary[:60]}…")


def pop_last_session() -> dict | None:
    """
    Return AND remove the most recent session entry.
    Calling this consumes the entry so it is never repeated in future briefings.
    """
    with _lock:
        try:
            memory   = safe_store.read_json(MEMORY_PATH, {})
            sessions = memory.get("sessions", [])
            if not isinstance(sessions, list) or not sessions:
                return None
            entry = sessions.pop()          # remove the last entry
            memory["sessions"] = sessions
            safe_store.write_json(MEMORY_PATH, memory)
            return entry
        except Exception as e:
            print(f"[Memory] ⚠️ pop_last_session error: {e}")
            return None