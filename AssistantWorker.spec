# -*- mode: python ; coding: utf-8 -*-
#
# AssistantWorker.spec — PyInstaller build specification
#
# Build:   pyinstaller AssistantWorker.spec
# Output:  dist\AssistantWorker\AssistantWorker.exe
#
# IMPORTANT: onedir only.  All path resolution in this project uses
# Path(sys.executable).parent — a onefile build would break every lookup.

import sys
import os
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, collect_dynamic_libs

ROOT = Path(SPECPATH)   # repo root (where this .spec lives)
LIGHTWEIGHT = globals().get("AW_LIGHTWEIGHT", False)
BUILD_NAME = "AssistantWorker-lightweight" if LIGHTWEIGHT else "AssistantWorker"
sys.path.insert(0, str(ROOT))
from scripts.build_support import isolate_native_search_path
isolate_native_search_path()

# ── Icon ──────────────────────────────────────────────────────────────────
# Use new icon if available, fall back to legacy jarvis.ico
_icon = ROOT / "config" / "assistant_worker.ico"
if not _icon.exists():
    _icon = ROOT / "config" / "jarvis.ico"
ICON = str(_icon)

# ── Data files (bundled read-only assets) ─────────────────────────────────
# Format: (source_glob_or_path, dest_dir_inside_bundle)
datas = [
    # Core assets
    (str(ROOT / "core" / "prompt.txt"),       "core"),
    (str(ROOT / "core" / "face_model.obj"),   "core"),

    # Config assets
    (str(ROOT / "config" / "jarvis.ico"),     "config"),
]

# The interface's words and the Malayalam font (with its licence)
datas += [(str(_f), "localization") for _f in sorted((ROOT / "localization").glob("*.json"))]
datas += [(str(_f), "assets/fonts") for _f in sorted((ROOT / "assets" / "fonts").iterdir())]

# Add assistant_worker.ico only if it exists
_new_icon_src = ROOT / "config" / "assistant_worker.ico"
if _new_icon_src.exists():
    datas.append((str(_new_icon_src), "config"))

# Dashboard static files
_static = ROOT / "dashboard" / "static"
if _static.is_dir() and not LIGHTWEIGHT:
    for _f in sorted(_static.iterdir()):
        if _f.is_file():
            datas.append((str(_f), "dashboard/static"))

# Actions directory — loaded dynamically by core/action_loader.py
_actions = ROOT / "actions"
for _f in sorted(_actions.glob("*.py")):
    datas.append((str(_f), "actions"))

# Plugins directory — user-installable; bundle the built-in ones
_plugins = ROOT / "plugins"
for _f in (() if LIGHTWEIGHT else sorted(_plugins.glob("*.py"))):
    datas.append((str(_f), "plugins"))

# openwakeword models (if already downloaded)
try:
    import importlib.util
    _oww_spec = None if LIGHTWEIGHT else importlib.util.find_spec("openwakeword")
    if _oww_spec is None:
        raise ImportError("Wake word excluded or absent")
    _oww_models = Path(_oww_spec.origin).resolve().parent / "resources" / "models"
    if _oww_models.is_dir():
        for _mf in sorted(_oww_models.iterdir()):
            if _mf.is_file():
                datas.append((str(_mf), "openwakeword/resources/models"))
except Exception:
    pass  # openwakeword not installed — wake word is opt-in anyway

# Collect package data for packages that ship their own resources
try:
    if not LIGHTWEIGHT:
        datas += collect_data_files("openwakeword", include_py_files=False)
except Exception:
    pass

try:
    datas += collect_data_files("sounddevice")
except Exception:
    pass

# PyInstaller's Qt hooks collect the used modules and plugins. Collecting all
# PyQt6 data also drags in unrelated QML/SQL plugins and their native libraries.

# ── Hidden imports ────────────────────────────────────────────────────────
hiddenimports = [
    # Reached only from tool files (bundled as data) or late imports, so analysis misses them.
    *collect_submodules("core.integrations"),  # the connectors are found by name at run time
    "core.productivity",
    "widgets.workspace_accounts",
    "core.approvals",
    "core.calendar",
    "core.career",
    "core.decisions",
    "core.meetings",
    "core.knowledge.graph",
    "core.tool_catalog",
    "core.llm_task",
    "core.notifications",
    "core.speech_chunks",
    "widgets.workspace",
    "core.agents.orchestrator",
    "core.agents.registry",
    "core.coding.changes",
    "core.coding.engine",
    "core.coding.git",
    "core.coding.repo",
    "core.documents.answers",
    "core.documents.export",
    "core.documents.extract",
    "core.documents.library",
    "core.documents.tables",
    "core.knowledge.context",
    "core.knowledge.conversations",
    "core.knowledge.habits",
    "core.knowledge.projects",
    "core.knowledge.recall",
    "core.knowledge.semantic",
    "core.knowledge.session",
    "core.knowledge.text",
    "core.research.engine",
    "core.research.fetch",
    "core.research.history",
    "core.workflows.builtin",
    "core.workflows.run",
    "core.workflows.scheduler",
    "core.workflows.store",
    "core.workflows.templates",
    "email.message", "email.parser", "email.policy", "csv", "difflib",
    "theme", "core.screen_context", "core.planner", "core.weather", "core.pointer", "core.live_speech", "core.windows_context", "core.agent_actions",
    "core.agent_runtime", "widgets.agent_controls", "widgets.conversation_log",
    "pywinauto", "pywinauto.controls.uiawrapper", "pywinauto.controls.uia_controls",
    "pywinauto.uia_element_info", "pythoncom",
    # Windows COM / shell
    "win32com.client",
    "win32com.shell",
    "win32api",
    "win32con",
    "win32gui",
    "win32process",
    "pywintypes",
    "winerror",
    "comtypes",
    "comtypes.client",
    "comtypes.automation",

    # Audio
    "pycaw",
    "pycaw.pycaw",
    "sounddevice",

    # Wake word (opt-in — include imports so it works if user installs it)
    "openwakeword",
    "openwakeword.model",
    "openwakeword.utils",
    "onnxruntime",

    # STT engines (all optional / user-selected)
    "faster_whisper",
    "vosk",
    "speech_recognition",

    # TTS engines (all optional / user-selected)
    "edge_tts",
    "kokoro",
    "pyttsx3",
    "pyttsx3.drivers",
    "pyttsx3.drivers.sapi5",

    # FastAPI / uvicorn
    "fastapi",
    "fastapi.middleware",
    "fastapi.middleware.cors",
    "uvicorn",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
    "starlette",
    "starlette.routing",
    "starlette.middleware",
    "starlette.responses",
    "starlette.websockets",
    "h11",
    "websockets",
    "httptools",
    "anyio",
    "anyio._backends._asyncio",
    "anyio._backends._trio",

    # Crypto
    "cryptography",
    "cryptography.hazmat.primitives.ciphers",
    "cryptography.hazmat.backends",
    "cryptography.hazmat.backends.openssl",

    # System
    "psutil",
    "wmi",
    "pynvml",

    # UI extras
    "qrcode",
    "qrcode.image.pil",
    "PyQt6.QtMultimedia",
    "PyQt6.QtMultimediaWidgets",
    "PyQt6.QtNetwork",
    "PyQt6.QtWebEngineWidgets",

    # Google AI
    "google.genai",
    "google.genai.types",

    # Other
    "pyautogui",
    "pyperclip",
    "mss",
    "cv2",
    "PIL",
    "PIL.Image",
    "ddgs",
    "bs4",
    "playwright",
    "yt_dlp",
    "openpyxl",
    "pptx",
    "docx",
    "pdfplumber",
    "pypdf",
    "pygetwindow",
    "win10toast",
    "pywinauto",
    "tinytuya",
    "paho.mqtt",
    "paho.mqtt.client",
    "google.auth",
    "google_auth_oauthlib",
    "googleapiclient",
    "send2trash",
    "youtube_transcript_api",
    "multipart",
    "python_multipart",
]

# Collect all submodules for packages with many internal imports
if LIGHTWEIGHT:
    _roots = {"theme", "core", "widgets", "win32com", "win32api", "win32con", "win32gui",
              "win32process", "pywintypes", "winerror", "comtypes", "pycaw", "sounddevice",
              "psutil", "google", "vosk", "pyttsx3", "pywinauto", "pythoncom", "PIL"}
    hiddenimports = [name for name in hiddenimports if name.split(".")[0] in _roots]

for _pkg in (("google.genai",) if LIGHTWEIGHT else ("uvicorn", "starlette", "fastapi", "anyio", "google.genai")):
    try:
        hiddenimports += collect_submodules(_pkg, filter=lambda name: ".tests" not in name and ".testing" not in name)
    except Exception:
        pass

# ── Analysis ──────────────────────────────────────────────────────────────
voice_binaries = []
try:
    voice_binaries += collect_dynamic_libs("vosk")
except Exception:
    pass

_lightweight_excludes = ["cv2", "playwright", "torch", "tensorflow", "onnxruntime", "openwakeword",
    "faster_whisper", "kokoro", "edge_tts", "dashboard", "fastapi", "uvicorn", "qrcode",
    "pptx", "docx", "openpyxl", "pdfplumber", "pypdf", "yt_dlp", "ddgs", "tinytuya",
    "paho", "googleapiclient", "google_auth_oauthlib", "pynvml", "wmi",
    "PyQt6.QtMultimedia", "PyQt6.QtMultimediaWidgets", "PyQt6.QtWebEngineWidgets",
    "PyQt6.QtQml", "PyQt6.QtQuick", "PyQt6.QtSql"] if LIGHTWEIGHT else []

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=sorted(set(voice_binaries)),
    datas=sorted(set(datas)),
    hiddenimports=sorted(set(hiddenimports)),
    hookspath=[str(ROOT / "hooks")],   # custom hooks dir (created below if needed)
    hooksconfig={},
    runtime_hooks=[],
    excludes=_lightweight_excludes + [
        # Keep the bundle lean — these are large and not needed
        "tkinter",
        "matplotlib",
        "scipy",
        "pandas",
        "IPython",
        "notebook",
        "jupyter",
        "sphinx",
        "pytest",
        "setuptools",
        "distutils",
        "_pytest",
    ],
    noarchive=False,
)

if LIGHTWEIGHT and sys.platform == "win32":
    def _native_voice_file(entry):
        name = Path(entry[0]).name.lower()
        return not (name.startswith("libportaudio") and
                    ("32bit" in name or "arm64" in name or name.endswith(".dylib")))
    a.binaries = [entry for entry in a.binaries if _native_voice_file(entry)]
    a.datas = [entry for entry in a.datas if _native_voice_file(entry)]

# ── PYZ ───────────────────────────────────────────────────────────────────
pyz = PYZ(a.pure, a.zipped_data, cipher=None)

# ── EXE ───────────────────────────────────────────────────────────────────
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,   # onedir: binaries go in COLLECT
    name=BUILD_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,               # UPX can corrupt Qt/audio DLLs — leave off
    console=False,           # no black CMD window in production
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=ICON,
    version=str(ROOT / "version_info.txt"),
)

# ── COLLECT (onedir bundle) ───────────────────────────────────────────────
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=BUILD_NAME,
)
