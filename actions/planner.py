"""Tasks, notes and the daily briefing. Reminders live in actions/reminder.py."""
from core import planner as store
from core.undo import push_undo


def _home_city() -> str:
    from memory.memory_manager import load_memory
    entry = (load_memory().get("identity") or {}).get("city", "")
    return str(entry.get("value", "") if isinstance(entry, dict) else entry).strip()


def briefing(city: str = "", online: bool = True) -> str:
    weather = ""
    if online:
        city = city or _home_city()
        if city:
            from core.weather import today
            weather = today(city) or "Today's weather could not be loaded."
        else:
            weather = "No weather: tell me your city and I'll remember it."
    return store.briefing(weather)


def delete_item(kind: str, item_id: int) -> str:
    item = store.remove(kind, item_id)

    def undo():
        store.restore(kind, item)
        return f"Put back '{item['text']}'."
    push_undo(f"deleted {kind[:-1]} '{item['text']}'", undo)
    return f"Deleted the {kind[:-1]} '{item['text']}'."


def set_done(item_id: int, done: bool) -> str:
    text = store.set_done(item_id, done)["text"]

    def undo():
        store.set_done(item_id, not done)
        return f"'{text}' is {'open' if done else 'done'} again."
    push_undo(f"{'finished' if done else 'reopened'} task '{text}'", undo)
    return f"Done: '{text}'." if done else f"'{text}' is open again."


def list_tasks() -> str:
    tasks = store.open_tasks()
    return "Open tasks:\n" + "\n".join(map(store.say_task, tasks)) if tasks else "No open tasks."


def list_notes(query: str = "") -> str:
    words = query.casefold().split()
    notes = [n for n in store.items("notes") if all(w in n["text"].casefold() for w in words)]
    return "Notes:\n" + "\n".join(f"#{n['id']} {n['text']}" for n in notes) if notes else "No notes found."


def planner(parameters: dict, player=None) -> str:
    def value(name):
        return str(parameters.get(name) or "").strip()
    action, text = value("action"), value("text")
    try:
        if action == "add_task":
            return "Added " + store.say_task(store.add_task(text, value("due"))) + "."
        if action == "list_tasks":
            return list_tasks()
        if action in ("complete_task", "reopen_task"):
            done = action == "complete_task"
            return set_done(store.find("tasks", text, among=lambda t: bool(t.get("done")) != done)["id"], done)
        if action == "set_due":
            task = store.set_due(store.find("tasks", text)["id"], value("due"))
            return "Changed: " + store.say_task(task) + "."
        if action == "delete_task":
            return delete_item("tasks", store.find("tasks", text)["id"])
        if action == "add_note":
            return f"Noted: {store.add_note(text)['text']}"
        if action == "list_notes":
            return list_notes(text)
        if action == "delete_note":
            return delete_item("notes", store.find("notes", text)["id"])
        if action == "briefing":
            return briefing(value("city"))
        return "Unknown planner action."
    except store.PlannerError as exc:
        return str(exc)


TOOL = {
    "name": "planner",
    "description": "The user's to-do list, notes and daily briefing, stored on this PC. Use 'briefing' for "
                   "\"what's my day?\" (today's reminders, open tasks and weather). For something that must "
                   "alert the user at a time, use reminder instead. If it asks which item was meant, ask the user.",
    "parameters": {"type": "OBJECT", "properties": {
        "action": {"type": "STRING", "enum": ["add_task", "list_tasks", "complete_task", "reopen_task", "set_due",
                                              "delete_task", "add_note", "list_notes", "delete_note", "briefing"]},
        "text": {"type": "STRING", "description": "The task or note to add; or words from an existing one, or its "
                                                  "number. For list_notes: optional words to search for."},
        "due": {"type": "STRING", "description": "For add_task and set_due: the due date, YYYY-MM-DD"},
        "city": {"type": "STRING", "description": "briefing only: a city other than the saved home city"}},
        "required": ["action"]},
    "handler": planner,
}
