"""Exploring a code folder: what is in it, where things are, how it is tested, what it depends on.

Only files inside the folder are read, never ones that hold keys.
"""
from __future__ import annotations

import ast
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

from core import file_safety
from core.coding import git
from core.knowledge.text import Index, words

MAX_FILES = 5000
MAX_FILE = 200_000
_SKIP = {".git", "node_modules", "__pycache__", ".venv", "venv", "env", "dist", "build", "target", ".idea",
         ".pytest_cache", ".mypy_cache", "bin", "obj", "vendor"}
_LANGUAGES = {".py": "Python", ".js": "JavaScript", ".jsx": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript",
              ".java": "Java", ".kt": "Kotlin", ".cs": "C#", ".go": "Go", ".rs": "Rust", ".c": "C", ".cpp": "C++",
              ".rb": "Ruby", ".php": "PHP", ".swift": "Swift", ".dart": "Dart"}
_BINARY = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip", ".exe", ".dll", ".so", ".pyc",
           ".woff", ".woff2", ".ttf", ".mp3", ".mp4", ".wav", ".db", ".sqlite", ".bin", ".onnx", ".lock"}


class CodeError(ValueError):
    """A sentence for the user."""


class Repo:
    def __init__(self, folder):
        text = str(folder or "").strip().strip('"')
        if not text:
            raise CodeError("Which folder? Name it, or set a current project with its folder.")
        root = Path(text).expanduser()
        if not root.is_dir():
            raise CodeError(f"There is no folder at {root}.")
        self.root = root.resolve()
        if (file_safety.is_secret(self.root) or self.root == Path(self.root.anchor)
                or self.root == Path.home().resolve()):
            raise CodeError("Choose the project's own folder, not a whole drive, your home folder or a key folder.")
        self._files: list | None = None

    def path(self, relative: str) -> Path:
        """A file inside the folder. Anything that leads outside it, into .git or to keys is refused."""
        relative = str(relative or "").strip().replace("\\", "/")
        if not relative or os.path.isabs(relative) or ":" in relative:
            raise CodeError(f"“{relative}” is not a path inside the project.")
        target = (self.root / relative).resolve()
        if target == self.root or not target.is_relative_to(self.root):
            raise CodeError(f"“{relative}” leads outside the project.")
        if any(part.lower().rstrip(" .") == ".git" for part in target.relative_to(self.root).parts):
            raise CodeError("The .git folder is left alone.")
        if file_safety.is_secret(target):
            raise CodeError(f"{relative}: {file_safety.SECRET_REFUSAL}")
        return target

    def files(self) -> list:
        """Paths relative to the folder, without what git ignores and without key files."""
        if self._files is None:
            found = self._listed()
            out = []
            for name in found:
                try:
                    path = self.path(name)
                except CodeError:
                    continue
                if path.is_file() and path.suffix.lower() not in _BINARY:
                    out.append(name)
                if len(out) >= MAX_FILES:
                    break
            self._files = sorted(out)
        return self._files

    def _listed(self) -> list:
        if git.is_repository(self.root) and git.available():
            try:
                out = git.git(self.root, "ls-files", "-co", "--exclude-standard", "-z")
                return [n for n in out.split("\0") if n and not _SKIP & set(Path(n).parts[:-1])]
            except git.GitError:
                pass  # settings that run things: read the folder instead
        out = []
        for folder, folders, names in os.walk(self.root):
            folders[:] = [f for f in folders if f not in _SKIP and not Path(folder, f).is_symlink()]
            out += [Path(folder, n).relative_to(self.root).as_posix() for n in names]
            if len(out) > MAX_FILES * 2:
                break
        return out

    def read(self, relative: str) -> str:
        path = self.path(relative)
        if not path.is_file():
            raise CodeError(f"There is no file {relative}.")
        if path.stat().st_size > MAX_FILE:
            raise CodeError(f"{relative} is too large to work on.")
        data = path.read_bytes()
        if b"\x00" in data[:4096]:
            raise CodeError(f"{relative} is not a text file.")
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            raise CodeError(f"{relative} is not UTF-8 text, so it is not edited.") from None

    def _texts(self):
        total = 0
        for name in self.files():
            try:
                text = self.read(name)
            except (CodeError, OSError):
                continue
            total += len(text)
            yield name, text
            if total > 20_000_000:
                return

    def search(self, query: str, limit: int = 40) -> list:
        """(file, line number, line) for lines holding the text, ignoring case."""
        needle = str(query or "").lower().strip()
        out = []
        if not needle:
            return out
        for name, text in self._texts():
            for number, line in enumerate(text.splitlines(), 1):
                if needle in line.lower():
                    out.append((name, number, line.strip()[:200]))
                    if len(out) >= limit:
                        return out
        return out

    def relevant(self, task: str, limit: int = 8) -> list:
        """The files most likely to matter for a task: by the words in their names and contents."""
        pairs = list(self._texts())
        if not pairs:
            return []
        named = [n for n, _ in pairs if n.lower() in task.lower() or Path(n).name.lower() in words_and_names(task)]
        ranked = Index([f"{n} {n} {n} {t[:20_000]}" for n, t in pairs]).search(task, limit)
        return list(dict.fromkeys(named + [pairs[i][0] for i, _ in ranked]))[:limit]

    def test_command(self) -> list:
        """The project's usual way of running its tests, or []."""
        files = set(self.files())
        if "package.json" in files:
            try:
                script = json.loads(self.read("package.json")).get("scripts", {}).get("test", "")
            except (ValueError, CodeError, AttributeError):
                script = ""
            if script and "no test specified" not in script:
                return ["npm.cmd" if os.name == "nt" else "npm", "test", "--silent"]
        if any(n == "pytest.ini" or n.startswith("tests/") and n.endswith(".py")
               or Path(n).name.startswith("test_") and n.endswith(".py") for n in files):
            python = self.root / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
            from core.runtime_environment import python_command
            return ([str(python)] if python.is_file() else python_command()) + ["-m", "pytest", "-q"]
        for marker, command in (("Cargo.toml", ["cargo", "test"]), ("go.mod", ["go", "test", "./..."])):
            if marker in files:
                return command
        if any(n.endswith((".sln", ".csproj")) for n in files):
            return ["dotnet", "test"]
        return []

    def overview(self) -> str:
        files = self.files()
        languages = Counter(_LANGUAGES[Path(n).suffix.lower()] for n in files if Path(n).suffix.lower() in _LANGUAGES)
        top = Counter(n.split("/")[0] + ("/" if "/" in n else "") for n in files)
        lines = [f"Folder: {self.root}", f"{len(files)} files. " +
                 (", ".join(f"{lang} {count}" for lang, count in languages.most_common(5)) or "No source files.")]
        lines.append("Top level: " + ", ".join(sorted(top)[:30]))
        command = self.test_command()
        lines.append("Tests: " + (" ".join(command[-3:]) if command else "no test setup found"))
        if git.is_repository(self.root):
            try:
                lines.append("git: " + git.status(self.root).splitlines()[0].removeprefix("## ")
                             + f", {len(git.changed_files(self.root))} files with uncommitted changes")
            except (git.GitError, IndexError) as error:
                lines.append(f"git: {error}")
        readme = next((n for n in files if n.lower() in ("readme.md", "readme.txt", "readme.rst", "readme")), "")
        if readme:
            try:
                lines.append(f"From {readme}: " + " ".join(self.read(readme).split())[:600])
            except CodeError:
                pass
        return "\n".join(lines)

    def dependencies(self) -> str:
        """Declared dependencies, ones without a fixed version, and Python imports nothing declares."""
        declared: dict = {}
        files = self.files()
        for name in files:
            base = Path(name).name.lower()
            try:
                if base.startswith("requirements") and base.endswith(".txt"):
                    for line in self.read(name).splitlines():
                        found = re.match(r"^\s*([A-Za-z0-9][\w.\-]*)\s*(\[[^\]]*\])?\s*([<>=!~][^#;\\]*)?", line)
                        if found and not line.lstrip().startswith(("#", "-")):
                            declared[found[1]] = ((found[3] or "").strip(), name)
                elif base == "pyproject.toml":
                    import tomllib
                    for line in tomllib.loads(self.read(name)).get("project", {}).get("dependencies", []):
                        found = re.match(r"^([\w.\-]+)\s*(\[[^\]]*\])?\s*(.*)$", line)
                        if found:
                            declared[found[1]] = (found[3].split(";")[0].strip(), name)
                elif base == "package.json":
                    data = json.loads(self.read(name))
                    for key in ("dependencies", "devDependencies"):
                        for package, version in (data.get(key) or {}).items():
                            declared[package] = (str(version), name)
            except (ValueError, CodeError, OSError):
                continue
        lines = [f"{len(declared)} declared dependencies."]
        loose = sorted(p for p, (version, _) in declared.items() if not re.match(r"^(==)?\d", version))
        if loose:
            lines.append("Without a fixed version: " + ", ".join(loose[:30]))
        missing = self._undeclared(declared)
        if missing:
            lines.append("Imported by Python files but not declared (check the names): " + ", ".join(missing[:30]))
        lines.append("Whether newer or vulnerable versions exist was not checked; that needs the package index.")
        return "\n".join(lines)

    def _undeclared(self, declared: dict) -> list:
        python = [n for n in self.files() if n.endswith(".py")]
        local = {Path(n).parts[0].removesuffix(".py") for n in python} | {Path(n).stem for n in python}
        known = {p.lower().replace("-", "_") for p in declared}
        other_names = {"pil": "pillow", "cv2": "opencv_python", "yaml": "pyyaml", "bs4": "beautifulsoup4",
                       "docx": "python_docx", "pptx": "python_pptx", "sklearn": "scikit_learn", "google": "google_genai",
                       "win32api": "pywin32", "win32gui": "pywin32", "win32con": "pywin32", "win32process": "pywin32",
                       "win32com": "pywin32", "pythoncom": "pywin32", "dotenv": "python_dotenv", "serial": "pyserial"}
        missing = set()
        for name in python:
            try:
                tree = ast.parse(self.read(name))
            except (SyntaxError, ValueError, CodeError, OSError):
                continue
            for node in ast.walk(tree):
                modules = ([a.name for a in node.names] if isinstance(node, ast.Import)
                           else [node.module] if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module
                           else [])
                for module in modules:
                    top = module.split(".")[0]
                    if (top not in sys.stdlib_module_names and top not in local
                            and top.lower() not in known and other_names.get(top.lower(), "") not in known):
                        missing.add(top)
        return sorted(missing)

    def around_errors(self, error_text: str, context: int = 6) -> list:
        """(file, line, the lines around it) for places in the project an error message points at."""
        found = []
        patterns = (r'File "([^"]+)", line (\d+)', r"([\w./\\\-]+\.\w{1,5})\((\d+),\d+\)",
                    r"([\w./\\\-]+\.\w{1,5}):(\d+)")
        seen = set()
        for pattern in patterns:
            for name, number in re.findall(pattern, str(error_text)):
                name, number = name.replace("\\", "/"), int(number)
                match = next((f for f in self.files()
                              if name == f or name.endswith("/" + f) or f.endswith("/" + name.removeprefix("./"))), "")
                if not match or (match, number) in seen:
                    continue
                seen.add((match, number))
                try:
                    lines = self.read(match).splitlines()
                except CodeError:
                    continue
                start = max(0, number - 1 - context)
                snippet = "\n".join(f"{i + 1:5} {line}" for i, line in
                                    enumerate(lines[start:number + context], start))
                found.append((match, number, snippet))
        return found[-6:]


def words_and_names(text: str) -> set:
    return set(words(text)) | {w.strip(".,:;()'\"").lower() for w in str(text).split()}
