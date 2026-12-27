"""Tool files are shipped as data, so the builder does not see what they import. Anything only they
use has to be named in the build file, or the installed app lacks it while the source one works."""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _file(module):
    base = ROOT.joinpath(*module.split("."))
    for found in (base.with_suffix(".py"), base / "__init__.py"):
        if found.is_file():
            return found
    return None


def _imports(file):
    for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (name.name for name in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            yield node.module
            yield from (f"{node.module}.{name.name}" for name in node.names)


def test_the_build_includes_everything_the_tools_import():
    spec = (ROOT / "AssistantWorker.spec").read_text(encoding="utf-8")
    todo = re.findall(r'"((?:core|widgets|memory)(?:\.\w+)+)"', spec) + ["main", "ui", "theme"]
    seen: set = set()
    while todo:
        module = todo.pop()
        file = _file(module)
        if file and module not in seen:
            seen.add(module)
            todo += list(_imports(file))
    needed = {m for tool in (ROOT / "actions").glob("*.py") for m in _imports(tool)
              if m.startswith(("core", "memory", "widgets")) and _file(m)}
    missing = sorted(m for m in needed - seen if not m.startswith("core.integrations"))  # collected whole
    assert not missing, f"add to hiddenimports in AssistantWorker.spec: {missing}"
