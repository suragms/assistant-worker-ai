import os
import shutil
import subprocess
import sys
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


def get_base_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


BASE_DIR         = get_base_dir()
API_CONFIG_PATH  = BASE_DIR / "config" / "api_keys.json"
_aw_projects = Path.home() / "Desktop" / "AssistantWorkerProjects"
_legacy_projects = Path.home() / "Desktop" / "JarvisProjects"
PROJECTS_DIR     = _legacy_projects if (_legacy_projects.exists() and not _aw_projects.exists()) else _aw_projects
MAX_FIX_ATTEMPTS = 5
# Model choice, timeout and fallback ladder all live in core/gemini.py.
from core import file_safety, gemini
from core.runtime_environment import python_command

# A package name, with extras and versions. No addresses, paths or pip options.
_PACKAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(\[[A-Za-z0-9,._-]+\])?"
                      r"((==|>=|<=|~=|!=|>|<)[A-Za-z0-9.*+!_-]+(,(==|>=|<=|~=|!=|>|<)[A-Za-z0-9.*+!_-]+)*)?")
_ARCHIVES = (".whl", ".zip", ".egg", ".gz", ".tgz", ".bz2", ".xz", ".tar")
_NODE_SUFFIXES = (".js", ".mjs", ".cjs")

MODEL_PLANNER    = gemini.SMART
MODEL_WRITER     = gemini.SMART

def _get_api_key() -> str:
    with open(API_CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)["gemini_api_key"]


def _get_model(model_name: str = gemini.SMART):
    """Planning and writing whole files — the reasoning tier, and a long
    deadline because the answer is a source file rather than a sentence."""
    class _W:
        def generate_content(self, contents):
            resp = gemini.call(contents, tier=model_name, timeout_ms=60000)
            if resp is None:
                raise RuntimeError("every Gemini model on the ladder failed")
            return resp

    return _W()


def _strip_fences(text: str) -> str:
    text = text.strip()
    text = re.sub(r"^```[a-zA-Z]*\r?\n?", "", text)
    text = re.sub(r"\r?\n?```\s*$", "", text)
    return text.strip()


def _is_rate_limit(error: Exception) -> bool:
    msg = str(error).lower()
    return "429" in msg or "quota" in msg or "resource_exhausted" in msg


def _parse_traceback(output: str, project_files: list[str]) -> tuple[str | None, int | None]:

    pattern = re.compile(r'File ["\']([^"\']+\.py)["\'],\s+line\s+(\d+)', re.IGNORECASE)
    matches = pattern.findall(output)

    for raw_path, line_str in reversed(matches):
        raw_name = Path(raw_path).name
        for pf in project_files:
            if Path(pf).name == raw_name or pf == raw_path or raw_path.endswith(pf):
                return pf, int(line_str)

    return None, None


def _classify_error(output: str) -> str:

    low = output.lower()

    if any(x in low for x in ("no module named", "modulenotfounderror", "importerror")):
        return "dependency_error"

    if "syntaxerror" in low or "invalid syntax" in low:
        return "syntax_error"
    
    if "cannot import" in low or "importerror" in low:
        return "import_error"

    if any(x in low for x in (
        "traceback", "exception", "error:", "nameerror", "typeerror",
        "attributeerror", "valueerror", "keyerror", "indexerror",
        "zerodivisionerror", "filenotfounderror", "permissionerror",
    )):
        return "runtime_error"

    return "none"


def _plain_package(name: str) -> bool:
    name = str(name or "")
    return bool(_PACKAGE.fullmatch(name)) and not re.split(r"[\[<>=!~]", name)[0].lower().endswith(_ARCHIVES)


def _inside(project_dir: Path, relative) -> Path | None:
    """Where a planned file goes; None when it would leave the project or is a settings or key file."""
    text = str(relative or "").replace("\\", "/")
    if not text or text.startswith("/") or ":" in text or any(
            part.startswith(".") or not part.strip(" .") for part in text.split("/")):
        return None
    target = (project_dir / text).resolve()
    if not target.is_relative_to(project_dir) or file_safety.is_secret(target):
        return None
    return target


def _new_folder(name: str) -> Path:
    """A folder of its own, so an earlier project of the same name is left alone."""
    number, folder = 1, PROJECTS_DIR / name
    while folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        number += 1
        folder = PROJECTS_DIR / f"{name}_{number}"
    folder.mkdir(parents=True, exist_ok=True)
    return folder.resolve()

class RateLimitError(Exception):
    pass


def _plan_project(description: str, language: str) -> dict:
    model = _get_model(MODEL_PLANNER)

    prompt = f"""You are a senior software architect. Create a minimal, complete file plan for this project.

Language: {language}
Description: {description}

Return ONLY valid JSON — no markdown, no explanation:
{{
  "project_name": "snake_case_name",
  "entry_point": "main.py",
  "files": [
    {{
      "path": "main.py",
      "description": "Entry point — what it does and which modules it imports",
      "imports": ["utils.helpers", "core.engine"]
    }},
    {{
      "path": "utils/helpers.py",
      "description": "Helper utilities — what functions it exposes",
      "imports": []
    }}
  ],
  "dependencies": ["requests"]
}}

Critical rules:
1. List files in DEPENDENCY ORDER — files with no imports come first, entry point comes last.
2. The "imports" field must list every other project module this file imports (dot-notation, e.g. "utils.helpers").
3. Keep it minimal — only files truly needed.
4. Entry point must be in the files list.
5. Use relative paths only (e.g. "utils/helpers.py", not absolute paths).
6. Standard library modules (os, sys, json, etc.) do NOT go in "dependencies".

JSON:"""

    try:
        response = model.generate_content(prompt)
        raw = _strip_fences(response.text)
        return json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError(f"Planner returned invalid JSON: {e}\nRaw: {response.text[:300]}")
    except Exception as e:
        if _is_rate_limit(e):
            raise RateLimitError(str(e))
        raise

def _write_file(
    file_info: dict,
    project_description: str,
    all_files: list[dict],
    language: str,
    project_dir: Path,
    already_written: dict[str, str],
) -> str:
    model = _get_model(MODEL_WRITER)

    file_path = file_info["path"]
    file_desc = file_info.get("description", "")
    file_imports = file_info.get("imports", [])

    file_list = "\n".join(
        f"  [{i+1}] {f['path']}: {f.get('description', '')}"
        for i, f in enumerate(all_files)
    )

    dependency_context = ""
    for dep_dotted in file_imports:
        dep_path = dep_dotted.replace(".", "/") + ".py"
        if dep_path in already_written:
            code_snippet = already_written[dep_path][:2000]
            dependency_context += f"\n\n--- {dep_path} (you must import from this) ---\n{code_snippet}"

    lang_rules = ""
    if language.lower() == "python":
        lang_rules = """
Python-specific rules:
- Use type hints for all function signatures.
- Add docstrings for all public functions and classes.
- Use if __name__ == "__main__": guard in the entry point.
- For relative imports within the project, use: from utils.helpers import foo  (match the project structure exactly).
- Do NOT use implicit relative imports (from . import ...) unless it's a proper package with __init__.py.
- If this is a package subdirectory, create __init__.py files where needed."""
    elif language.lower() in ("javascript", "typescript", "js", "ts"):
        lang_rules = """
JS/TS-specific rules:
- Use ES modules (import/export), not CommonJS (require).
- Add JSDoc comments for all exported functions.
- Handle promise rejections with try/catch in async functions."""

    prompt = f"""You are a senior {language} developer writing production-quality code for a real project.

Project goal: {project_description}

Complete project file structure (in dependency order):
{file_list}

{f"Dependencies this file must import from other project files:{dependency_context}" if dependency_context else ""}

Your task: Write the complete, working code for: {file_path}
Purpose of this file: {file_desc}
{f"This file imports from: {', '.join(file_imports)}" if file_imports else "This file has no project-internal imports."}

{lang_rules}

General rules:
- Output ONLY raw code. Absolutely no explanation, no markdown, no triple backticks.
- Write COMPLETE, RUNNABLE code — no placeholders, no "# TODO", no "pass" stubs.
- Every import must either be from the standard library, listed dependencies, or the project files shown above.
- Match import paths EXACTLY to the file paths in the project structure (e.g. if file is "utils/helpers.py", import as "from utils.helpers import ...").
- Use proper error handling (try/except) where I/O or network calls are made.
- The code must work correctly when the project entry point is run from the project root directory.

Code for {file_path}:"""

    try:
        response = model.generate_content(prompt)
        code = _strip_fences(response.text)

        full_path = project_dir / file_path
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_text(code, encoding="utf-8")

        print(f"[DevAgent] ✅ Written: {file_path} ({len(code)} chars)")
        return code

    except Exception as e:
        if _is_rate_limit(e):
            raise RateLimitError(str(e))
        raise

def _open_vscode(project_dir: Path) -> bool:
    found = shutil.which("code")
    if os.name == "nt":  # the program itself, not the code.cmd script, which needs a shell
        places = [Path(found).parent.parent / "Code.exe"] if found else []
        places += [Path.home() / "AppData" / "Local" / "Programs" / "Microsoft VS Code" / "Code.exe",
                   Path(r"C:\Program Files\Microsoft VS Code\Code.exe")]
        found = next((str(place) for place in places if place.is_file()), None)
    if not found:
        return False
    try:
        subprocess.Popen([found, str(project_dir)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        print(f"[DevAgent] VS Code did not open: {e}")
        return False
    time.sleep(1.5)
    print(f"[DevAgent] 💻 VSCode opened: {project_dir}")
    return True


@dataclass
class _Project:
    folder: Path
    entry: Path
    description: str
    language: str
    files: list          # the plan's entries, all inside the folder
    codes: dict          # path in the folder -> what was written there
    packages: list       # to install, after a yes
    refused: list        # asked for, but not package names
    timeout: int
    log: Callable


def _environment_python(folder: Path) -> Path:
    return folder / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _interpreter(project_dir: Path, entry: Path) -> list[str]:
    """Who runs the starting file. The model's own run command is never used."""
    if entry.suffix.lower() == ".py":
        own = _environment_python(project_dir)
        return [str(own)] if own.is_file() else python_command()
    node = shutil.which("node") if entry.suffix.lower() in _NODE_SUFFIXES else None
    return [node] if node else []


def _install(project: _Project) -> str:
    """Into the project's own environment, never the app's. Returns '' when it worked."""
    python = _environment_python(project.folder)
    try:
        if not python.is_file():
            made = subprocess.run(
                [*python_command(), "-I", "-m", "venv", str(project.folder / ".venv")],
                capture_output=True, text=True, errors="replace", timeout=300, cwd=str(Path.home()))
            if made.returncode != 0 or not python.is_file():
                return f"Could not set up the project's environment: {made.stderr[-300:]}"
        result = subprocess.run(
            [str(python), "-I", "-m", "pip", "install", *project.packages],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=300, cwd=str(project.folder / ".venv"))
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"The packages could not be installed: {e}"
    return "" if result.returncode == 0 else f"The packages could not be installed: {result.stderr[-300:]}"


def _run_project(project: _Project) -> tuple[str, bool]:
    """What the program printed, and whether it reported an error."""
    command = [*_interpreter(project.folder, project.entry), str(project.entry)]
    project.log(f"Running {project.entry.name}")
    try:
        result = subprocess.run(
            command,
            capture_output=True, text=True,
            encoding="utf-8", errors="replace",
            timeout=project.timeout,
            cwd=str(project.folder)
        )
    except subprocess.TimeoutExpired:
        return (f"Still running after {project.timeout}s, so it was stopped. No error was reported; "
                "a server or a window usually stays open like this.", False)
    except OSError as e:
        return f"Run error: {e}", True

    parts = [f"{label}:\n{text.strip()}" for label, text in
             (("STDOUT", result.stdout), ("STDERR", result.stderr)) if text.strip()]
    output = "\n\n".join(parts) or "Ran with no output."
    return output, result.returncode != 0 or (bool(parts) and _classify_error(output) != "none")


def _missing_package(output: str, project: _Project) -> str:
    """The package a 'No module named' error asks for, unless it is the project's own or Python's."""
    match = re.search(r"No module named ['\"]([A-Za-z0-9_.-]+)['\"]", output)
    name = match.group(1).split(".")[0] if match else ""
    own = name and ((project.folder / name).exists() or (project.folder / f"{name}.py").exists())
    if not name or own or name in sys.stdlib_module_names or project.entry.suffix.lower() != ".py":
        return ""
    name = name.replace("_", "-")
    return name if _plain_package(name) and name not in project.packages else ""


def _ask_to_run(project: _Project, attempt: int, note: str = "") -> str:
    """Nothing is installed or run until the files have been shown and allowed."""
    from core.legacy_policy import approve_programs
    details = [f"Folder: {project.folder}", f"Starts: {project.entry.relative_to(project.folder).as_posix()}"]
    if project.packages:
        details.append("Downloads and installs from the internet into this project: "
                       + ", ".join(project.packages))
    if project.refused:
        details.append("Not installed, install these yourself if you trust them: " + ", ".join(project.refused))
    programs = [project.entry] + [project.folder / name for name in project.codes
                                  if project.folder / name != project.entry]
    title = f"Run {project.folder.name}" + (f", attempt {attempt}" if attempt > 1 else "")
    answer = approve_programs("dev_agent_run", title, details, programs,
                              lambda: _run_approved(project, attempt))
    return f"{note}{answer}"


def _run_approved(project: _Project, attempt: int) -> str:
    """The part the user said yes to: install, run once, and if it fails fix and ask again."""
    name = project.folder.name
    problem = _install(project) if project.packages else ""
    output, failed = _run_project(project)
    if problem:
        output = f"{problem}\n\n{output}"
    project.log(f"Output preview: {output[:150]}")
    if not failed:
        return f"Project '{name}' ran without errors. Saved to: {project.folder}\n\n{output}"

    gave_up = f"I couldn't fully fix '{name}'. It is saved at {project.folder}.\n\nLast error:\n{output[:600]}"
    if attempt >= MAX_FIX_ATTEMPTS:
        return gave_up
    missing = _missing_package(output, project)
    if missing:
        project.packages.append(missing)
        return _ask_to_run(project, attempt + 1, f"It needs a package that is not installed: {missing}.\n")
    try:
        updated = _fix_files(
            error_output=output,
            project_description=project.description,
            all_files=project.files,
            file_codes=project.codes,
            language=project.language,
            project_dir=project.folder,
            entry_point=project.entry.relative_to(project.folder).as_posix(),
        )
    except RateLimitError:
        return f"Rate limit reached during the fix. {gave_up}"
    if not any(code != project.codes.get(path) for path, code in updated.items()):
        return gave_up
    project.codes.update(updated)
    return _ask_to_run(project, attempt + 1,
                       f"It failed, and the files have been changed:\n{output[:600]}\n\n")

def _fix_files(
    error_output: str,
    project_description: str,
    all_files: list[dict],
    file_codes: dict[str, str],
    language: str,
    project_dir: Path,
    entry_point: str,
) -> dict[str, str]:

    model = _get_model(MODEL_PLANNER)

    error_file, error_line = _parse_traceback(error_output, list(file_codes.keys()))
    error_type = _classify_error(error_output)

    files_to_fix: list[str] = []

    if error_file:
        files_to_fix.append(error_file)
        if error_type == "import_error":
            for fi in all_files:
                if error_file.replace("/", ".").replace(".py", "") in fi.get("imports", []):
                    p = fi["path"]
                    if p not in files_to_fix:
                        files_to_fix.append(p)
    else:
        files_to_fix.append(entry_point)

    updated_codes: dict[str, str] = {}

    for fix_path in files_to_fix:
        current_code = file_codes.get(fix_path, "")

        other_ctx = ""
        for fp, code in file_codes.items():
            if fp != fix_path and code:
                snippet = code[:1500] + ("..." if len(code) > 1500 else "")
                other_ctx += f"\n--- {fp} ---\n{snippet}\n"

        line_hint = f"\nError appears to be near line {error_line} in this file." if (
            error_line and fix_path == error_file
        ) else ""

        prompt = f"""You are an expert {language} debugger. Fix the broken file below.

Project goal: {project_description}

All project files:
{chr(10).join(f"  - {f['path']}: {f.get('description', '')}" for f in all_files)}

Other files for context (read-only — fix only the target file):
{other_ctx[:3500]}

File to fix: {fix_path}{line_hint}
Error type: {error_type}

Error output:
{error_output[:2500]}

Current (broken) code:
{current_code}

Rules:
- Output ONLY the complete fixed code. No explanation, no markdown, no backticks.
- Fix ALL errors visible in the error output.
- Keep all existing correct logic — do not remove working features.
- Ensure import paths match the actual project file structure exactly.
- Do NOT introduce new bugs or remove error handling.

Fixed code for {fix_path}:"""

        try:
            response = model.generate_content(prompt)
            fixed = _strip_fences(response.text)

            full_path = project_dir / fix_path
            full_path.parent.mkdir(parents=True, exist_ok=True)
            full_path.write_text(fixed, encoding="utf-8")

            updated_codes[fix_path] = fixed
            print(f"[DevAgent] 🔧 Fixed: {fix_path}")

        except Exception as e:
            if _is_rate_limit(e):
                raise RateLimitError(str(e))
            print(f"[DevAgent] ⚠️ Could not fix {fix_path}: {e}")

    return updated_codes

def _build_project(
    description: str,
    language: str,
    project_name: str,
    timeout: int,
    speak=None,
    player=None,
) -> str:

    def log(msg: str):
        print(f"[DevAgent] {msg}")
        if player:
            player.write_log(f"[DevAgent] {msg}")

    log("Planning project structure...")
    try:
        plan = _plan_project(description, language)
    except RateLimitError:
        msg = "Rate limit reached, sir. Please try again in a moment."
        if speak: speak(msg)
        return msg
    except ValueError as e:
        msg = f"Planning failed: {e}"
        if speak: speak(msg)
        return msg

    proj_name    = project_name or plan.get("project_name", "jarvis_project")
    proj_name    = re.sub(r"[^\w\-]", "_", str(proj_name))[:60] or "project"
    project_dir  = _new_folder(proj_name)

    files, refused_files = [], []
    for info in plan.get("files", []):
        target = _inside(project_dir, info.get("path"))
        if target is None:
            refused_files.append(str(info.get("path")))
        else:
            files.append({**info, "path": target.relative_to(project_dir).as_posix()})
    entry        = _inside(project_dir, plan.get("entry_point", "main.py"))
    wanted       = [str(d).strip() for d in plan.get("dependencies", []) if str(d).strip()]

    skipped = (f"These were not written, being outside the project or settings files: "
               f"{', '.join(refused_files)}.\n") if refused_files else ""
    if skipped:
        log(skipped.strip())
    log(f"Project: {project_dir.name} | Files: {len(files)}")

    def _dep_sort_key(fi: dict) -> int:
        return len(fi.get("imports", []))

    sorted_files = sorted(files, key=_dep_sort_key)

    file_codes: dict[str, str] = {}

    for file_info in sorted_files:
        file_path = file_info.get("path", "")
        if not file_path:
            continue

        log(f"Writing {file_path}...")
        for attempt in range(2):
            try:
                code = _write_file(
                    file_info=file_info,
                    project_description=description,
                    all_files=files,
                    language=language,
                    project_dir=project_dir,
                    already_written=file_codes,
                )
                file_codes[file_path] = code
                time.sleep(0.4)
                break
            except RateLimitError:
                if attempt == 0:
                    log("Rate limit — waiting 20s...")
                    time.sleep(20)
                else:
                    log(f"Rate limit retry failed for {file_path}, skipping.")
            except Exception as e:
                log(f"Failed to write {file_path}: {e}")
                break

    if not file_codes:
        msg = "I could not write any project files, sir."
        if speak: speak(msg)
        return msg

    _open_vscode(project_dir)

    written = f"{skipped}The files are in {project_dir}."
    if entry is None or entry.relative_to(project_dir).as_posix() not in file_codes:
        return f"{written} It was not run: the plan's starting file is not one of them."
    python_project = entry.suffix.lower() == ".py"
    if not _interpreter(project_dir, entry):
        if python_project:
            return f"{written} It was not run: Python is not installed on this computer."
        if entry.suffix.lower() in _NODE_SUFFIXES:
            return f"{written} It was not run: Node is not installed on this computer."
        return f"{written} It was not run: only Python and Node programs are started."

    packages = [d for d in wanted if python_project and _plain_package(d)]
    project = _Project(
        folder=project_dir, entry=entry, description=description, language=language, files=files,
        codes=file_codes, packages=packages, refused=[d for d in wanted if d not in packages],
        timeout=timeout, log=log)
    return _ask_to_run(project, 1, f"{written}\n")


def dev_agent(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
    speak=None,
) -> str:
    p            = parameters or {}
    description  = p.get("description", "").strip()
    language     = p.get("language", "python").strip()
    project_name = p.get("project_name", "").strip()
    try:
        timeout = min(max(int(p.get("timeout", 30)), 1), 600)
    except (TypeError, ValueError):
        timeout = 30

    if not description:
        return "Please describe the project you want me to build, sir."

    return _build_project(
        description  = description,
        language     = language,
        project_name = project_name,
        timeout      = timeout,
        speak        = speak,
        player       = player,
    )


# ── Tool declaration (auto-discovered by core/action_loader.py) ──────────────
TOOL = {
    "name": "dev_agent",
    "description": ("Builds complete multi-file projects from scratch: plans, writes files and opens VSCode, then "
                    "shows them and asks before installing packages, running and fixing errors."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "description": {
                "type": "STRING",
                "description": "What the project should do"
            },
            "language": {
                "type": "STRING",
                "description": "Programming language (default: python)"
            },
            "project_name": {
                "type": "STRING",
                "description": "Optional project folder name"
            },
            "timeout": {
                "type": "INTEGER",
                "description": "Run timeout in seconds (default: 30)"
            }
        },
        "required": [
            "description"
        ]
    },
    "handler": dev_agent,
}
