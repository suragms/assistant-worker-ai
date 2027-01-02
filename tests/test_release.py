"""The build files say the same version, and the installer keeps its promises."""
import re
from pathlib import Path

from core.version import FILE_VERSION, VERSION

ROOT = Path(__file__).resolve().parent.parent


def read(name):
    return (ROOT / name).read_text(encoding="utf-8-sig")


def test_the_version_is_semantic_and_the_same_everywhere():
    assert re.fullmatch(r"\d+\.\d+\.\d+(-[0-9A-Za-z.]+)?", VERSION)
    assert VERSION.startswith(".".join(map(str, FILE_VERSION[:3])))
    installer, windows = read("installer/AssistantWorker.iss"), read("version_info.txt")
    dotted = ".".join(map(str, FILE_VERSION))
    assert f'#define AppVersion     "{VERSION}"' in installer and f"VersionInfoVersion={dotted}" in installer
    assert f"filevers={FILE_VERSION}" in windows and f"prodvers={FILE_VERSION}" in windows
    assert f"u'FileVersion', u'{dotted}'" in windows and f"u'ProductVersion', u'{VERSION}'" in windows
    assert f"## [{VERSION}]" in read("CHANGELOG.md")


def test_a_per_user_install_writes_only_where_the_user_may():
    installer = read("installer/AssistantWorker.iss")
    assert "{commondesktop}" not in installer and "{autodesktop}" in installer
    assert not re.search(r"(?<!Suppressible)MsgBox\(", installer), "a silent run must not stop at a question"


def test_nobody_is_addressed_by_the_authors_name():
    """What the model is told about the user comes from the user's own settings."""
    for name in ("main.py", "core/prompt.txt"):
        assert "Surag" not in read(name), name
