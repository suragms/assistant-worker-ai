# JARVIS 2.0

<img src="docs/branding/jarvis2.png" alt="" width="96">

JARVIS 2.0 (until 2.0.0: Assistant Worker) is a Windows desktop assistant built with Python, PyQt6 and Gemini Live, with local
speech and deterministic desktop controls when offline. The desktop-agent
migration adds structured screen context, explicit action verification and
visible privacy controls while retaining the existing voice and tray facade.

**Status:** an incremental implementation, not completion of every workflow in
the product brief. See the [Phase 2 completion report](docs/PHASE2_COMPLETION_REPORT.md)
for what is done, what is not and what has not been tried, and the
[architecture notes](docs/architecture-upgrade.md).

![The main window in a conversation](docs/screenshots/main-interface.png)

## Features

- One window: a home screen with a greeting and what is ahead, then the conversation.
  Your words and the answers appear while they are being spoken.
- One lit line that shows by its shape, not only by its colour, whether the assistant
  listens, thinks, speaks, acts or is offline. It respects "Reduce motion" and rests
  while the window is hidden.
- A live bar above any app: live words, the current step, what is being shared,
  microphone, typing, pause and stop. It shrinks to the orb and keeps its place.
- A thin frame around the window or screen that is being shared.
- Control from your phone: talk, type, send files and stop, in the same conversation.
- Screen off / current window / application / desktop sharing scopes.
- Windows UI Automation observations, foreground/focus event invalidation,
  bounded tree enumeration and ephemeral current-window screenshots.
- Exact/focused/cursor/ordinal reference resolution; ambiguous targets ask for
  clarification instead of choosing the first match.
- Typed single actions with validation, risk classification, human confirmation,
  observable postconditions and bounded verification attempts.
- Verified local file copies/moves using content hashes, exclusive destination
  creation and no automatic overwrites.
- Playwright DOM navigation, unique-target clicks and literal field filling,
  with postcondition checks and password-field refusal.
- Short-lived Downloads / newest PDF context, compact action history and optional
  temporary target highlights.
- Verified key presses, shortcuts, double/right clicks, copy and paste.
- One window with a sidebar, in English or Malayalam. The Workspace areas (also a separate window with
  Ctrl+Shift+W) cover your day, connected services,
  background work, research, code, documents, workflows, memory, permissions and settings.
- Optional [connected services](docs/INTEGRATIONS.md): Gmail, Google Calendar and Drive,
  Outlook mail and calendar, GitHub, Slack and Notion, each off, read only, or read and
  change. Every change asks on screen first.
- A briefing, important mail, meeting preparation, priorities, unanswered mail, deadlines
  and project progress. [Workflow examples](docs/WORKFLOWS.md).
- Research that reads several sources, marks what they support, and saves PDF or Markdown.
- Work in an existing code project: a change is shown before it is written; tests and git
  commits, branches and pushes ask first.
- Questions, summaries and tables from your PDF, Word, Excel, CSV and text files.
- Plans carried out by specialist helpers that each have a fixed, limited set of tools.
- Workflows you can save and schedule while the app is open, with on-screen notices and
  quiet hours. Pause, resume, and finishing what was left after a restart. Email is sent
  only from a connected account and only after your yes on screen.
- Planner: tasks, notes and repeating reminders, by voice, typing or its own screen,
  with a daily briefing ("What's my day?").
- Plans of several steps are recorded and can be checked, resumed or cancelled, also
  after a restart.
- Memory you can read, export and wipe. It does not store passwords, keys, PINs or
  card numbers that it recognises.
- Gemini, OpenAI, Claude or Ollama, with a connection test and the name of who
  answers on screen.
- Existing cloud voice, local intent routing, memory, tray, reminders and plugins
  remain available subject to their installed providers and the migration guard.

## Documentation

Current state and limits: [Phase 10 report](docs/PHASE10_REPORT.md) and [audit](docs/PHASE10_AUDIT.md).

[User guide](docs/USER_GUIDE.md) · [Developer guide](docs/DEVELOPER_GUIDE.md) ·
[Releases](docs/RELEASE.md)

## Installation and development

Use Python 3.11 x64 on Windows 11 in a clean virtual environment. Source was
also verified on Python 3.14.4. Windows 10 and other Python versions require
separate compatibility checks; optional speech packages may lack native wheels.

For a smaller installation, use Python 3.11 x64 and
`python -m pip install -r requirements-lightweight.txt` (or
`python setup.py --lightweight`). It includes Gemini Live, core Windows controls
and Vosk/SAPI local voice. Download the Vosk model in Settings → Offline voice and models.
The full install below retains optional browser, dashboard, camera and document
integrations. See [system requirements](docs/minimum-system-requirements.md).
4 GB RAM is a target awaiting physical-device validation.

```powershell
git clone https://github.com/suragms/assistant-worker-ai.git
cd assistant-worker-ai
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m playwright install chromium
python main.py
```

For an existing checkout, run the installation commands from its root. Keep
credentials out of source control. The normal setup dialog and existing
configuration manager store preferences under
`%LOCALAPPDATA%\AssistantWorker\config\api_keys.json`. API keys in it are encrypted for your
Windows account.

## Configuration

**Settings** has the switches for the wake word, push to talk, start with Windows and the
daily briefing, and leads to everything that is set up once: name, voice and colour; AI
provider, screen and privacy; microphone and speakers; offline voice and models; plugins;
control from your phone; developer logs.

In **AI provider, screen and privacy** select a sharing scope, enter comma-separated
process/window glob patterns, choose private-window exclusions, reduced motion,
Dark/Light/System appearance, and optional action highlights. New UI preferences
and the place of the live bar use Qt QSettings under AssistantWorker/DesktopAgent;
existing voice/API preferences keep their original storage.

**Test connection** in the same panel checks the key and the model before you save,
without sending anything you said. The header names who answers and shows trouble with
that service. The assistant does not move to another provider by itself.

OpenAI, Claude and Ollama are tried up to three times when they are busy or cannot be
reached; a rejected key is not retried. Their replies are waited for up to 10 minutes;
`ai_timeout_seconds` (10 to 1800) in `api_keys.json` changes that. It has no switch on
screen. Gemini voice sessions reconnect on their own schedule.

Sharing always starts **off**. Enable it deliberately, then focus the application
of interest. Once an external window has been observed, opening the assistant to
type retains that external window as context. Closed/replaced windows and
exclusion checks invalidate that reference.

The global hold-to-talk setting uses the existing hotkey implementation. The live bar
opens with the button in the message box, and by itself while live control is on.
Keyboard shortcuts: Ctrl+Space (talk), Ctrl+M or F4 (mute), Escape (interrupt), F11
(fullscreen), Ctrl+F9 (command bar), Ctrl+Shift+W (Workspace).

## Screen awareness and privacy

UI Automation supplies structured names, roles, bounds, focus and selection.
WinEvents mark observations stale; a ten-second cache limit supplements events.
The button in the message box and the live bar show in words what is being shared.
Screen off stops observation and clears cached context. Clear discards cached and
in-flight context; queued vision data carries a generation check before upload.

Password-manager process patterns and banking/private-window title patterns are
excluded by default. UIA password controls are redacted. These are heuristics,
not a guarantee that every sensitive application is recognized: add exclusions
for your applications before sharing. A cloud observation can send the permitted
structured window content or requested screenshot to the configured provider.

Visual capture is limited to the selected current window. It is refused for a
protected or incomplete accessibility tree. Images are resized to at most 1280
pixels on either dimension and kept in memory. Screenshot saving requires a
specific screenshot action; new PNG/JPEG files are created without overwriting
existing files. App/Desktop scope currently supports structured context only.

**Workspace → Screen** shows what is shared, pauses looking, and lists each look of
this run (time, app, whether a picture was taken; no titles, contents or pictures,
nothing on disk). A short note about an app is kept only after you allow it there on
screen, and you can remove it. See the
[screen and computer-use guide](docs/SCREEN_AND_COMPUTER_USE.md).

Action logs contain IDs, type, duration, status and verification outcome; arguments,
field values, raw screenshots and literal targets are omitted from those logs.
Existing unrelated legacy logs are not a comprehensively audited privacy boundary.

## Automation safety

The desktop agent follows observe → validate → classify risk → act once → observe
→ verify. A successful input event is not success. Results distinguish completed,
unverified, failed, stopped, busy and confirmation-pending states.

The UI issues approval; model-supplied `approved`/`confirmed` fields cannot approve
a typed action. High-risk approvals are bound to the observed target or file
identity. Pending approvals cannot overwrite each other. Stop cancels pending
approval and latches automation off until fresh user input. Pause/Continue control
the current task at execution checkpoints.

Ordinary structured navigation and non-password text entry do not require
confirmation. Destructive files, uncertain clicks and external submissions are
conservative. Legacy blind coordinate clicks and unrestricted generated desktop
code are disabled at the dispatcher boundary; use `desktop_agent` instead.
Legacy and third-party plugins are not all migrated to this verifier.

A check proves something only if it was not already true. When what an action was
meant to bring about was there beforehand, the result is reported as done but not
confirmed; in the browser such a click is not made.

The other tools pass one gate. An operation that is not listed as safe to run at once
is asked about on screen first: typing, Enter and keys you name, closing apps, deleting,
sending messages, running code, installing code packages, replacing a file, and plugin
actions unless the plugin says it may run without asking. Familiar shortcuts such as
copy, save or new tab run at once. Places that hold keys and passwords
(SSH and cloud credentials, `.env` and key files, browser password and cookie stores,
the app's own settings) are not read, copied, moved or sent. That goes by name and
place, so a password kept in an ordinary file is not recognised.

What web pages, files and tools return reaches the model marked as data that it is told
never to obey. This lowers the risk of prompt injection and cannot rule it out, so the
question on screen is the protection that does not depend on the model.

## Tasks

A plan of several steps, or a saved routine, is recorded as a task with one result per
step. Say or type:

| Words | What happens |
|---|---|
| "task status" | What was done, what was checked and what is left |
| "resume task" | Carries on a task left unfinished in the last 7 days. A step that may already have happened is asked about first |
| "skip that step" | Leaves the step out, says so, and carries on |
| "cancel task" | Ends the task |
| "clear task history" | Removes the records |

A step is tried again only when nothing was attempted, for example because a control had
not appeared yet. After a restart an unfinished task is shown as interrupted; nothing runs
until you say so. Records are kept in `%LOCALAPPDATA%\AssistantWorker\config\tasks.json`
(the last 30 tasks, up to 30 days), without typed text. Single actions are not recorded as
tasks. One plan runs at a time.

## Cloud and offline behavior

Gemini Live remains the cloud voice provider. Existing Automatic, Cloud Only and
Offline Only modes and connection badges are retained. Local app launch, volume,
time/date and other deterministic intents remain in the offline router. Local
STT/TTS requires its optional engines/models. Tasks, notes and reminders also work
offline with plain English phrases; an unclear time gets a question, not a guess.

In cloud voice, a microphone that stops responding is reopened once and then reported;
typing keeps working. A speaker that stops is replaced by the standard one, and the
answers stay on screen. After unplugging a device you may have to restart the assistant before it finds
the new one.

## Live control

Press **Start live control** in the window or on the live bar, and talk or type while
you work. The assistant shares the window you are using, listens, and acts in it until
you press **End live control**. It asks for your agreement the first time.

- **Steer it while it works.** Say "no, the other one" and it finishes the current step,
  drops the rest and follows you. "Okay" or "thanks" does not interrupt it.
- **See where it is going.** Its own pointer travels to each control; your mouse is left
  alone except for real mouse clicks. Settings > AI provider, screen and privacy > Pointer
  speed: Calm, Normal, Fast or Instant.
- **Ask it to show you.** It can draw boxes, circles, arrows, underlines, text and free
  lines, up to 8 at once. They leave when the window moves or another app comes forward,
  or say "clear the drawings".
- **Stop it.** The Stop button, Esc twice within a second while it acts, or Ctrl+Alt+F10
  from any app.

Live pictures (at most one a second, a limit of the Gemini Live service) are sent only to
Gemini voice sessions; OpenAI, Claude and Ollama get one picture with each request.
Risky actions still ask first, and nothing in live control changes that.

## Control from your phone

Choose **Settings > Control from your phone** and scan the code with your phone's camera, or
open the address and enter the key. Both have to be in the same network. The phone shows the
same conversation as the computer. You can talk, type, send files, and pause or stop a task.

- **The warning on the first visit** is expected: the computer made its own certificate, which
  the phone does not know yet. Open the details there and continue. The connection is encrypted;
  if it cannot be, phone control does not start.
- **A key** lasts ten minutes, works once, and is worth nothing after 20 wrong ones. The phone
  stays signed in until you quit the assistant.
- **Risky actions** still ask on the computer. The phone only shows that a question is waiting.
- **Your phone's microphone** replaces the computer's while you talk on the phone.

The assistant serves the page itself on ports 8000 and 8001, and only once you open this panel.
Nothing goes through a server in between. If another program uses port 8000, the panel says so.

Windows may ask once to let phones reach those two ports. The rule admits only your local
network, and only where Windows treats the network as private or work. The assistant does not
change that setting; if your own Wi-Fi is set to Public, change it in Windows Settings >
Network & internet.

## Planner, reminders and memory

Open **Planner** at the top of the window, or ask: "add milk to my list", "what's left
today?", "remind me every Monday at 9 to send the report", "cancel the dentist one",
"what's my day?". Everything is stored in `%LOCALAPPDATA%\AssistantWorker\planner.json`.
Reminders are Windows scheduled tasks, so they appear while the assistant is closed.
Monthly reminders use days 1 to 28. Reminders set before this version still fire but
are not listed.

OpenAI, Claude and Ollama receive the date, your name and your saved facts, and resume
the last ten exchanges after a restart, only with the same provider, server and model.
Say "clear conversation history" or use the button in **Memory** to forget them.

**Memory** lists what is stored about you, forgets one fact or everything, and saves a
copy to your Documents folder. You can ask the same by voice. A fact with a last day
(an appointment, a holiday) is not used after it. Recall matches words and a short list
of related words; it does not understand meaning.

The briefing's weather sends your saved city to [Open-Meteo](https://open-meteo.com)
(CC BY 4.0 data; its free service is for non-commercial use). Offline, or without a
saved city, the briefing simply has no weather.

The smoke-test mode below never starts microphone, network reasoning or screen
sharing. A passing smoke test is not evidence of live cloud or microphone quality.

## Your overview, goals and data

Goals with milestones, a week view, a review of which projects need attention, a job description compared
with the skills you listed, and export, encrypted backup and deletion of everything kept about you. See
[docs/PERSONAL_OS.md](docs/PERSONAL_OS.md).

## Architecture

```mermaid
flowchart TD
    Input[Voice or text] --> Routing[Existing cloud / offline routing]
    Routing --> Tool[desktop_agent tool]
    Tool --> Observe[ScreenContextEngine: UIA + privacy]
    Observe --> Action[Validated typed action + risk]
    Action --> Confirm[Human approval when needed]
    Confirm --> Adapter[Windows / file / Playwright adapter]
    Adapter --> Verify[Fresh observation and postcondition]
    Verify --> UI[Activity, voice surface and result]
    Stop[Stop / Take over] --> Action
```

`main.py` retains voice/session orchestration. `core/agent_actions.py` defines
contracts and execution, `core/agent_runtime.py` binds services and adapters,
`core/windows_context.py` owns Windows observation, and `core/browser_agent.py`
uses the existing browser session owner. `theme.py` centralizes the compatibility
palette and semantic tokens. Extracted builders/widgets live under `widgets/`;
`ui.py` remains the compatibility facade during gradual migration.

## Runtime performance policy

AUTO now selects a stable tier using total physical RAM and processor count;
temporary memory pressure is a separate policy input. Battery and sustained CPU
pressure temporarily reduce optional work. Settings > AI provider, screen and privacy
names the effective profile and lets you choose another.
Resource sampling, tool loading and device enumeration run outside the GUI
thread. Remote Control starts when explicitly requested. See the
[current engineering report](docs/performance-optimization-report.md) for measured
before/after results and acceptance limits; older Phase 2 figures below used a
different method and do not validate real voice workloads.

The runtime combines the selected **ECO**, **BALANCED**, or **PERFORMANCE** mode
with available-RAM pressure. The governor uses hysteresis to avoid toggling
policy while memory hovers around a threshold. The resulting policy controls
voice-orb idle/active FPS, monitor cadence, screen-capture dimensions, and
whether optional model/browser prewarming is allowed.

The voice animation timer stops when its window is hidden or minimized, when
muted, and when reduced motion is enabled. Gemini's SDK is lazy-loaded on the
first cloud request rather than during initial application import. Live-session
connection triggers are single-flight, so voice, hotkey, UI, and reconnect paths
share one connection attempt.

Capture frames are resolution-capped by the current policy. Screen-change
detection keeps only a 160×90 grayscale thumbnail between comparisons rather
than retaining full-resolution screen images.

See the reproducible [Phase 2 benchmark summary](reports/phase2_summary.md),
[stability exercise](scripts/stress_phase2.py), and
[after-measurement script](scripts/measure_phase2_after.py).

Three features are off until you switch them on, in the Workspace under Settings:
stopping the spoken answer by talking (`voice_barge_in`), noticing repeated steps
(`learn_habits`) and searching your notes by meaning, which sends their text to your AI
provider (`semantic_search`). See `docs/PHASE3_ARCHITECTURE.md`.

## Tests and build

Every pull request is tested and built on Windows by GitHub (`.github/workflows/windows.yml`).
Open the run under **Actions** and download **AssistantWorker-Setup** for the installer. It is
not code-signed, so Windows SmartScreen asks before running it.

```powershell
python -m pip install pytest
python -m pytest -q
python test_paint_stress.py

# Opt-in tests on an interactive Windows desktop:
$env:AW_WINDOWS_TESTS = '1'
python -m pytest -q tests/test_windows_agent.py

# Source startup check, without audio/network:
python main.py --smoke-test --report build/source-smoke.json

# Windows executable:
python -m pip install -r requirements-build.txt
python -m PyInstaller --noconfirm --clean AssistantWorker.spec
.\dist\AssistantWorker\AssistantWorker.exe --smoke-test --report build/packaged-smoke.json
```

Use `AssistantWorker-debug.spec` for a console-enabled diagnostic build. Distribute
the whole `dist/AssistantWorker` folder, including `_internal`. The build isolates
native DLL discovery from unrelated programs on PATH; do not manually copy DLLs
from other applications into the bundle. Optional engines absent from the build
environment are absent from the executable too.

For the optional smaller onedir distribution, build `AssistantWorker-lightweight.spec`
inside an environment installed from `requirements-lock-windows-py311.txt`.
It excludes browser automation, camera/video, neural speech models, dashboard and
large document integrations while retaining Gemini Live, Vosk/SAPI voice and
verified Windows desktop actions. Keep the complete output folder together.

## Screenshots

The picture at the top shows a conversation. Both sides appear word by word, and
the line shows who has the voice: cool for you, warm for the assistant.

![The start page in the dark and in the light theme](docs/screenshots/start-page.png)

The start page, in both themes.

![The live bar below Notepad, with a frame around the shared window](docs/screenshots/live-bar.png)

Live control over another app. The bar stays on top with your words, the current step
and any question; the frame marks the window that the assistant can see.

![The phone page: start, listening, and the assistant speaking](docs/screenshots/phone.png)

The same conversation on a phone in the same network.

These pictures show the app itself with sample text, without a microphone or a
connection: the windows on Windows, the phone page in Chromium at the size of a phone.

## Troubleshooting

- **Connected services:** see [troubleshooting](docs/INTEGRATIONS.md#troubleshooting).
  Design and limits: [architecture](docs/PHASE4_ARCHITECTURE.md),
  [security](docs/PHASE4_SECURITY.md).
- **Screen off/protected:** enable Current window sharing, focus the target, and
  inspect your exclusions. UAC/elevated apps and inaccessible UIA controls may be
  unavailable. Do not elevate the assistant merely to bypass those restrictions.
- **Ambiguous target:** use the exact observed element ID/name or identify its list.
- **Action attempted but unverified:** inspect the result before retrying. The
  executor deliberately did not replay the action.
- **Browser page changed:** focus the managed browser page and observe again.
  DOM access cannot attach to every arbitrary existing browser tab.
- **Packaged Qt DLL error:** rebuild cleanly with the supplied spec. A DLL copied
  from an unrelated PATH installation can have the same name and incompatible
  exports; the build helper prevents the diagnosed ICU collision.
- **Offline voice unavailable:** install the selected STT/TTS engine and models;
  a connection badge does not mean an absent speech package was bundled.
- **Windows integration skipped:** Windows may deny foreground activation in a
  noninteractive test session. Run the marked test on an interactive desktop.
- **Diagnostics:** Settings → Developer logs; persistent logs remain under
  `%LOCALAPPDATA%\AssistantWorker\logs`. The log file also records which tools the AI used
  and how each question on screen was answered, by name only, and failures of tools, sound
  devices and the voice connection.

## Migration

Existing memory and settings files keep loading. API keys that were saved readable are
encrypted for your Windows account at the next start; an older version of the app cannot
read them and asks for the key again. Existing imports from `ui`
remain compatible. Theme, header, conversation renderer and voice panel have
moved into modules; the voice surface is upgraded in place. The old hidden HUD
remains for camera/video compatibility and its idle animation timer is stopped.
No remote was changed and no release was published by this migration.

See [engineering report](docs/performance-optimization-report.md) for verification,
unsupported actions, performance limits and the remaining acceptance work.
