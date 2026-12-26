"""Plain-English planner commands for when no AI is available.

Only clear phrases match. A time that is missing or not understood gets a question,
never a guess.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from core import planner
from core.planner import PlannerError

_LIST = r"(?:to-?\s?do |tasks? |shopping )?list"
_SHOW = r"(?:show|list|read)(?: me)?(?: all)?(?: my| the)?"
_DROP = r"(?:delete|remove|cancel)(?: the| my)?"

_RULES = [(name, re.compile(pattern, re.I)) for name, pattern in (
    ("list_reminders", rf"(?:what|which) reminders (?:do i have|are set|have i set)|{_SHOW} reminders|what are my reminders"),
    ("set_reminder", r"(?:(?:can|could) you )?(?:please )?(?:remind me|(?:set|add|create) (?:a |an )?reminder)\b(.*)"),
    ("cancel_reminder", rf"{_DROP} reminder(?: to| about| for)? (.+)|{_DROP} (.+?) reminder"),
    ("briefing", r"(?:what's|what is|how's|how is|how does) my day(?: like| look| looking| look like)?(?: today)?"
                 r"|(?:give me )?(?:my |the )?daily briefing|brief me"),
    ("list_tasks", rf"what(?:'s| is) (?:left|still open|on my {_LIST})(?: to do)?(?: for)?(?: today)?"
                   rf"|{_SHOW} (?:tasks|{_LIST})|what are my tasks"),
    ("delete_task", rf"{_DROP} task (.+)|(?:delete|remove|take) (.+?) (?:from|off) (?:my|the) {_LIST}"),
    ("add_task", rf"(?:add|put) (.+?) (?:to|on) (?:my|the) {_LIST}|add (?:a )?(?:new )?(?:task|to-?do)(?: to)?:? (.+)"),
    ("complete_task", r"mark (.+?) (?:as )?(?:done|completed?|finished)|(?:complete|finish) (?:the )?task (.+)"
                      r"|(?:tick|check) off (.+)"),
    ("list_notes", rf"{_SHOW} notes|what are my notes"),
    ("delete_note", rf"{_DROP} note(?: about)? (.+)"),
    ("add_note", r"(?:take|make|add|write)(?: down)? a note(?: that| saying)?:? (.+)|note(?: down)?:? (.+)"),
)]


def matches(text: str) -> tuple[str, str] | None:
    """(command, what it is about), or None when the text is not a planner command."""
    spoken = " ".join(text.replace("\u2019", "'").split()).rstrip(".!?")
    for name, pattern in _RULES:
        match = pattern.fullmatch(spoken)
        if match:
            return name, next((g for g in match.groups() if g), "").strip()
    return None


def handle(text: str, now: datetime | None = None) -> str:
    """The reply to a planner command, or "" when the text is not one."""
    command = matches(text)
    if not command:
        return ""
    try:
        return _run(*command, now or datetime.now())
    except PlannerError as exc:
        return str(exc)


def _run(name: str, said: str, now: datetime) -> str:
    from actions.planner import briefing, planner as tool
    from actions.reminder import create, reminder
    if name == "set_reminder":
        return create(*parse_reminder(said, now))
    if name == "list_reminders":
        return reminder({"action": "list"})
    if name == "cancel_reminder":
        return reminder({"action": "cancel", "message": said})
    if name == "briefing":
        return briefing(online=False)
    return tool({"action": name, "text": said})


# ── Times ────────────────────────────────────────────────────────────────────

_ONES = "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen " \
        "sixteen seventeen eighteen nineteen".split()
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50}
_NUMBERS = {word: n for n, word in enumerate(_ONES, 1)} | _TENS | {
    f"{tens} {one}": value + n for tens, value in _TENS.items() for n, one in enumerate(_ONES[:9], 1)}
_WORDS = "|".join(sorted(_NUMBERS, key=len, reverse=True))
_HOURS = "|".join(sorted(_ONES[:12], key=len, reverse=True))
_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_DAY = "|".join(_DAYS)
_MONTHS = "january february march april may june july august september october november december".split()
_MONTH = "|".join(_MONTHS)
_PART = r"(?: (?:in the )?(?P<part>morning|afternoon|evening|night))?"
_PART_HOUR = {"morning": 9, "afternoon": 15, "evening": 18, "night": 20}
_CUT = "\0"  # stands where a time phrase was taken out

ASK_TIME = "What time? For example: remind me to call Asha tomorrow at 5 pm."


def _number(word: str) -> int:
    word = word.lower()
    return int(word) if word.isdigit() else 1 if word in ("a", "an") else _NUMBERS[word]


def parse_reminder(said: str, now: datetime) -> tuple[str, datetime, str]:
    """(message, first time, repeat). Raises PlannerError with a question if unsure."""
    rest, taken = said, {}

    def take(pattern):
        nonlocal rest
        match = re.search(pattern, rest, re.I)
        if match:
            rest = rest[:match.start()] + _CUT + rest[match.end():]
            taken.update({k: v for k, v in match.groupdict().items() if v})
        return match

    if re.search(r"\b(?:half|quarter) (?:past|to)\b|\bhalf an hour\b", rest, re.I):
        raise PlannerError("Please say the time like 9:30, or in 30 minutes.")

    # Repeats
    repeat, day = "none", None
    if take(rf"\b(?:every|each) day\b{_PART}|\bdaily\b"
            r"|\b(?:every|each) (?P<part2>morning|afternoon|evening|night)\b"):
        repeat = "daily"
    elif take(rf"\b(?:every|each) (?:weekday|working day)\b{_PART}|\bon weekdays\b"):
        repeat = "weekdays"
    elif take(rf"\b(?:every|each) (?P<weekday>{_DAY})\b{_PART}"):
        repeat = "weekly"
    elif take(r"\b(?:every|each) week\b|\bweekly\b"):
        repeat = "weekly"
    elif take(r"\b(?:every|each) month\b|\bmonthly\b"):
        repeat = "monthly"
    if re.search(r"\b(?:every|each)\b", rest, re.I):
        raise PlannerError("I can repeat a reminder every day, every weekday, every week on one day, or every month.")

    # Days
    relative = take(rf"\bin (?P<count>an?|\d{{1,4}}|{_WORDS}) (?P<unit>minute|hour|day|week)s?\b")
    if not relative and "weekday" not in taken:
        if take(rf"\btomorrow\b(?!'){_PART}"):
            day = now.date() + timedelta(days=1)
        elif take(rf"\btoday\b(?!'){_PART}|\btonight\b(?!')|\bthis (?P<part2>morning|afternoon|evening)\b"):
            day = now.date()
        elif take(rf"(?:\b(?:on|next|this) |^)(?P<weekday>{_DAY})\b(?!'){_PART}"):
            pass
        elif match := take(r"\b(?:on )?(?P<iso>\d{4}-\d\d-\d\d)\b"):
            try:
                day = date.fromisoformat(match["iso"])
            except ValueError:
                raise PlannerError("That date does not exist.") from None
        elif match := (take(rf"\b(?:on )?(?:the )?(?P<dom>\d{{1,2}})(?:st|nd|rd|th)?(?: of)? (?P<month>{_MONTH})\b")
                       or take(rf"\b(?:on )?(?P<month>{_MONTH}) (?P<dom>\d{{1,2}})(?:st|nd|rd|th)?\b(?!:)")
                       or take(r"\bon the (?P<dom>\d{1,2})(?:st|nd|rd|th)\b")):
            day = _calendar_day(int(match["dom"]), match.groupdict().get("month"), now.date())
    if "part" not in taken:
        take(r"\bin the (?P<part>morning|afternoon|evening)\b")
    part = (taken.get("part") or taken.get("part2") or ("night" if "tonight" in said.lower() else "")).lower()

    if relative and taken["unit"].lower() in ("minute", "hour"):
        clock = None
    else:
        clock = _take_clock(take)
        if clock is None and not part and not relative:
            raise PlannerError(ASK_TIME)
    if re.search(rf"{_CUT}[ ,]*(?:and|or)\b[^{_CUT}]*(?:{_CUT}|\bhalf\b|\b(?:{_DAY})\b|\d)", rest, re.I):
        raise PlannerError("Please give me one time for each reminder.")

    message = _message(rest)
    if relative:
        unit = taken["unit"].lower()
        when = now + timedelta(**{unit + "s": _number(taken["count"])})
        if clock or part:
            hour, minute = _hour(clock, part)
            return message, when.replace(hour=hour, minute=minute, second=0, microsecond=0), repeat
        if when.second or when.microsecond:  # whole minutes only, never earlier than asked
            when = when.replace(second=0, microsecond=0) + timedelta(minutes=1)
        return message, when, repeat

    hour, minute = _hour(clock, part)
    fixed = part or (clock and (clock[2] or clock[0] > 12 or clock[0] == 0))
    if "weekday" in taken:
        ahead = (_DAYS.index(taken["weekday"].lower()) - now.weekday()) % 7
        when = datetime.combine(now.date() + timedelta(days=ahead), datetime.min.time()).replace(hour=hour, minute=minute)
        return message, when if when > now else when + timedelta(days=7), repeat
    when = datetime.combine(day or now.date(), datetime.min.time()).replace(hour=hour, minute=minute)
    if when <= now and not fixed and hour < 12 and when + timedelta(hours=12) > now and repeat == "none":
        when += timedelta(hours=12)  # "at 9", said at 14:00, means this evening
    if when <= now and day is None and repeat == "none":
        when += timedelta(days=1)
    return message, when, repeat


def _calendar_day(number: int, month: str | None, today: date) -> date:
    index = _MONTHS.index(month.lower()) + 1 if month else None
    day = today
    for _ in range(366 * 4 + 1):
        if day.day == number and index in (None, day.month):
            return day
        day += timedelta(days=1)
    raise PlannerError("That date does not exist.")


def _take_clock(take):
    """(hour, minute, 'am'|'pm'|'') or None."""
    minutes = "|".join(w for w in _WORDS.split("|") if _NUMBERS[w] >= 10)
    hour = rf"(?P<hour>\d{{1,2}}|{_HOURS})"
    half = r"(?P<half>[ap])\.? ?m\b\.?"
    match = (take(rf"(?:\bat )?\b{hour}(?:[:.](?P<minute>\d\d)| (?P<spoken>{minutes}))? ?{half}")
             or take(r"(?:\bat )?\b(?P<hour>\d{1,2}):(?P<minute>\d\d)\b")
             or take(rf"\bat {hour}(?: (?P<spoken>{minutes}))?(?: o'?clock)?(?=\s*(?:$|{_CUT}|,|(?:to|that|about)\b))"))
    if not match:
        return None
    parts = match.groupdict()
    value, minute = _number(parts["hour"]), int(parts.get("minute") or 0)
    if parts.get("spoken"):
        minute = _number(parts["spoken"])
    side = {"a": "am", "p": "pm", "": ""}[(parts.get("half") or "").lower()]
    if minute > 59 or value > 23 or (side and not 1 <= value <= 12):
        raise PlannerError("That time does not exist. " + ASK_TIME)
    return value, minute, side


def _hour(clock, part: str) -> tuple[int, int]:
    if clock is None:
        return _PART_HOUR[part], 0
    hour, minute, side = clock
    if not side and part and 1 <= hour <= 12:
        side = "am" if part == "morning" else "pm"
    if side:
        return hour % 12 + (12 if side == "pm" else 0), minute
    # No am or pm: 1 to 6 is the afternoon, 7 to 11 the morning, 12 is noon.
    return hour + 12 if 1 <= hour <= 6 else hour, minute


def _message(rest: str) -> str:
    text = " ".join(rest.replace(_CUT, " ").split()).strip(" ,:")
    text = re.sub(r"^(?:to|that|about|for)\b\s*", "", text, flags=re.I)
    return re.sub(r"\s+(?:at|on|in)$", "", text, flags=re.I) or "Reminder"
