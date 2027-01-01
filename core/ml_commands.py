"""Malayalam phrases for the commands that work without an AI.

The AI understands Malayalam itself. This is only for the local matcher, which knows English: a clear
Malayalam sentence becomes the English command with the same meaning, and everything else is left alone.
Whole sentences only, so a sentence that merely mentions a word never triggers an action. Nothing here
skips a confirmation: the English command goes through the same gates.
"""
from __future__ import annotations

import re

from core.languages import has_malayalam

# "do it": ചെയ്യൂ, ചെയ്യുക, ചെയ്യുമോ
_DO = r"ചെയ്യ(?:ൂ|ുക|ുമോ|്)"
_SHOW = r"കാണിക്ക(?:ൂ|ുക|ുമോ|്)"
_OPEN = r"തുറക്ക(?:ൂ|ുക|ുമോ|്)"
_SOUND = r"(?:ശബ്ദം|വോളിയം|ഒച്ച)"
_COMPUTER = r"(?:കമ്പ്യൂട്ടർ|പിസി|PC|ലാപ്ടോപ്പ്)"

_RULES = [(command, re.compile(pattern, re.IGNORECASE)) for command, pattern in (
    ("stop", r"(?:അത് )?നിർത്ത(?:ൂ|ുക|്)"),
    ("pause", r"(?:ഒന്ന് )?(?:കാത്തിരിക്ക(?:ൂ|ുക)|നിൽക്ക(?:ൂ|ുക))"),
    ("resume", r"(?:പ്രവർത്തനം )?തുടര(?:ൂ|ുക)"),
    ("stop sharing", rf"(?:എന്റെ )?സ്ക്രീൻ (?:പങ്കിടൽ|പങ്കിടുന്നത്|നോക്കുന്നത്) നിർത്ത(?:ൂ|ുക)"),
    ("volume up", rf"{_SOUND} (?:ഒന്ന് )?(?:കൂട്ട(?:ൂ|ുക|്)|ഉയർത്ത(?:ൂ|ുക))"),
    ("volume down", rf"{_SOUND} (?:ഒന്ന് )?കുറയ്?ക്ക(?:ൂ|ുക|്)"),
    ("set volume to {0}", rf"{_SOUND} (\d{{1,3}}) ?%?(?: ?(?:ആക്ക(?:ൂ|ുക)|ആയി വെക്ക(?:ൂ|ുക)))?"),
    ("mute", rf"(?:{_SOUND} )?(?:മ്യൂട്ട് {_DO}|ഓഫ് {_DO})|{_SOUND} ഓൺ {_DO}"),
    ("open downloads", rf"ഡൗൺലോഡ്സ്(?: ഫോൾഡർ)? {_OPEN}"),
    ("open documents", rf"ഡോക്യുമെന്റ്സ്(?: ഫോൾഡർ)? {_OPEN}"),
    ("open calculator", rf"(?:കാൽക്കുലേറ്റർ|calculator) {_OPEN}"),
    ("open chrome", rf"(?:ക്രോം|chrome|ബ്രൗസർ) {_OPEN}"),
    ("open notepad", rf"(?:നോട്ട്പാഡ്|notepad) {_OPEN}"),
    ("shut down computer", rf"{_COMPUTER} (?:ഷട്ട് ?ഡൗൺ {_DO}|ഓഫ് {_DO})"),
    ("restart computer", rf"{_COMPUTER} റീ ?സ്റ്റാർട്ട് {_DO}"),
    ("battery", rf"ബാറ്ററി (?:എത്ര(?:യുണ്ട്| ഉണ്ട്| ബാക്കിയുണ്ട്)?|നില(?: {_SHOW})?)"),
    ("system status", rf"സിസ്റ്റം(?:ത്തിന്റെ)? (?:നില|സ്ഥിതി)(?: {_SHOW}| എന്താണ്)?"),
    ("what time is it", r"(?:ഇപ്പോൾ )?(?:സമയം|മണി) (?:എത്രയായി|എത്ര(?:യാണ്)?)"),
    ("what is today", r"ഇന്ന് (?:ഏത് ദിവസം(?:മാണ്|ാണ്)?|എന്താണ് തീയതി|തീയതി എത്ര(?:യാണ്)?)"),
    ("what's my day", r"ഇന്നത്തെ (?:എന്റെ )?(?:പരിപാടി|ദിവസം)(?: എന്താണ്| എങ്ങനെയുണ്ട്)?"),
    ("show my reminders", rf"(?:എന്റെ )?ഓർമ്മപ്പെടുത്തലുകൾ {_SHOW}"),
    ("show my tasks", rf"(?:എന്റെ )?ടാസ്കുകൾ {_SHOW}"),
    ("show my notes", rf"(?:എന്റെ )?കുറിപ്പുകൾ {_SHOW}"),
    ("add {0} to my list", rf"(.+?) (?:എന്റെ )?(?:ലിസ്റ്റിൽ|പട്ടികയിൽ) ചേർക്ക(?:ൂ|ുക|ണം)"),
    # What the home screen's suggestions put in the box
    ("run routine {0}", r"(.+?) എന്ന പതിവ് പ്രവർത്തിപ്പിക്ക(?:ൂ|ുക)"),
    ("remind me {0}", r"എന്നെ ഓർമ്മിപ്പിക്ക(?:ൂ|ുക) (.+)"),
    ("open {0}", r"തുറക്കുക (.+)"),
    ("take a note: {0}", r"(?:ഒരു )?കുറിപ്പ് (?:എഴുത(?:ൂ|ുക)|എടുക്ക(?:ൂ|ുക))[:,]? (.+)"),
)]


def to_english(text: str) -> str:
    """The English command a Malayalam sentence asks for, or "" when it is not clearly one."""
    if not has_malayalam(text):
        return ""
    # Zero-width joiners differ between keyboards and recognisers.
    said = " ".join(text.replace("\u200c", "").replace("\u200d", "").split()).rstrip(".!?।")
    for command, pattern in _RULES:
        if match := pattern.fullmatch(said):
            return command.format(*(group for group in match.groups() if group is not None))
    return ""
