# UI redesign and English / Malayalam

## The interface before
* One main window: a header with the assistant's name and a few pill buttons, a home view, the
  conversation with its composer, a voice pane, a settings pop-up and several sheets.
* Everything else lived in a second window, the Workspace: one 160 px list of 19 areas.
* Text was written straight into the widgets, in English only. There was no translation layer.
* Colours and fonts were partly in `theme.py` and partly repeated in widget stylesheets.

## The design now
* One window: a top bar (title, provider, search, language, voice, settings, theme, notifications),
  a collapsible sidebar with 14 places, and one page at a time. The sidebar folds to icons below
  1060 px; a choice made by hand is kept.
* `theme.py` holds the palette for the dark and light themes; `widgets/icons.py` the icons.
* The shell is `widgets/shell.py`. The pages are `app_dashboard.py`, `app_chat.py`,
  `app_voice.py` and `app_sections.py`. They reuse the Workspace pages, so no feature moved out
  of reach.

| Place | What is on it |
|---|---|
| Home Dashboard | greeting, assistant state, quick conversation, tasks, activity, connections, agents, overview, quick actions |
| AI Assistant | conversation with Markdown and code colouring, copy, regenerate, stop, history, clear, attachments, voice |
| Voice Assistant | state animation, microphone, talk and stop, languages, transcript, voice options |
| Agent Command Center, Task Manager, Project Intelligence, Coding Workspace, Research Center, Knowledge Base, Memory Center, Automation Center, Integrations, System Monitoring | the former Workspace areas, grouped, as tabs |
| Settings | General, Appearance, Language, Voice, AI Providers, Memory, Privacy, Integrations, Automation, Notifications, Advanced |

The dialogs (setup, planner, providers, privacy, phone, plugins, memory, permission questions) keep
their layouts. They take the new colours and are translated.

## How translation works
* The catalog key is the English sentence. `localization/ml.json` and `en.json` hold 916 entries.
* `core/i18n.py` looks a sentence up, fills `{fields}`, handles plurals and falls back to English.
* `widgets/localize.py` translates widgets as they appear or change, so switching needs no restart
  and screens contain no language conditions. Dropdowns keep English values and translate only what
  is drawn, so saved settings never contain translated words.
* `scripts/extract_strings.py` collects the sentences the code can show; a test fails when one has
  no Malayalam.
* Noto Sans Malayalam (OFL) ships in `assets/fonts/`.

## Conversation and voice
| | English | Malayalam |
|---|---|---|
| Typed conversation | yes | yes; the AI is told which language to answer in |
| Local commands without AI | yes | a fixed set of whole sentences (`core/ml_commands.py`) |
| Gemini Live voice | yes | listed by Google for Live audio models; not tried here |
| Offline recognition, Vosk | yes | no model; the app says so instead of returning wrong English |
| Offline recognition, Whisper | yes | accepted; small models are likely to be inaccurate |
| Edge voices | yes | `ml-IN-SobhanaNeural`, `ml-IN-MidhunNeural`; not tried here |
| Windows offline voice | yes | no Malayalam voice by default |

## Accessibility
Keyboard focus is visible, icon-only buttons have names and tooltips (translated), switches show
state by position as well as colour, the window is usable at 900×640 and at 150 % scaling, and
reduced motion is respected. No screen reader was run, and contrast was not measured with a tool.

## Measurements
Linux container, offscreen rendering; not a Windows PC.

| | |
|---|---|
| Window ready | 0.30 s |
| First visit to a page | median 21 ms, slowest 36 ms |
| Switching language | 51 ms to English, about 120 ms to Malayalam |
| Idle CPU | 0.5 % English, 1.2 % Malayalam |
| Peak memory | 124 MB |

## Not done or not verified
* Not tried by hand on Windows, or with a real microphone or speaker.
* The Malayalam text has not been reviewed by a native speaker.
* Still English: what the AI, your files and connected services write; the diagnostics report on the System page (made to be sent to whoever helps you); error text from outside
  libraries; some permission questions whose title or details are assembled from tool parameters
  (for example `Files: delete`, `Target:`, `Path:`); spoken offline replies (shown in Malayalam).
* Sheets and dialogs were recoloured and translated, not laid out again.

## Checks
* Tests: 1575 passed, 21 skipped, 1 failed. The failure
  (`test_offline_intent_routing_and_confirmation_gate`) happens on Linux before and after this change.
* Ruff clean, mypy clean (132 files), Bandit (medium and high) clean, start-up self-check passed.
* Evaluations: the same misses as before this change.
* Windows (GitHub Actions, commit 316395b): 1594 passed, 3 skipped; the installer built, installed
  and passed its start-up check. Nobody has looked at the interface on a Windows screen yet.
