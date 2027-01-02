# Changelog

All notable changes to JARVIS 2.0 (called Assistant Worker until 2.0.0) will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed
- New interface: one window with a collapsible sidebar, a top bar, a home dashboard and redesigned
  conversation, voice and settings pages. The Workspace areas are pages in it. New colours and icons.

### Added
- Malayalam interface with instant switching, and the Noto Sans Malayalam font
- Language choices for replies, speech input and speech output
- A set of Malayalam commands that work without an AI provider

### Fixed
- The planner window could crash the app after it was closed and a task then changed

## [2.0.0-beta.1] - 2026-12-31

### Changed (Phase 12)
- The product is called JARVIS 2.0, with a new icon. The data folder, program file and installer
  identity are unchanged, so upgrading keeps everything. A name you gave the assistant stays.

### Added (Phase 12)
- Check for updates on the About page: only when pressed, checksum verified, data backed up first
- Backups can be previewed before restoring, are read back after writing, include settings without
  keys, and can be scheduled daily or weekly
- Retry a failed or stopped task, save its report, and see how earlier tasks ended
- Privacy page: what is on and kept, permission history, conversation notes on or off
- Setup guide on first start, and any time from Settings
- Workflows for repository audit, code review, bug investigation, documentation, planning,
  research, job analysis, email drafting, meetings and applications

## [1.2.0-beta.1] - 2026-12-28

### Added (Phase 11)
- Decision help with a decision history
- Meeting action items and decisions from a transcript, each checked against its words
- Workflow export and import; a replaced workflow keeps the version before
- Reviewer and tester agents
- Duplicate file listing
- Team and Decisions pages; repository health check, software testing and release checklist workflows

## [1.1.0-beta.2] - 2026-12-27

### Added (Phase 10)
- A record of every tool run, not only workflow steps, including what was done after an approval
- A catalogue of the built-in tools: what each asks before, its time limit, how it last ran
- A time limit on tools that only look something up
- End-to-end test of the developer workflow

### Fixed (Phase 10)
- Saying goodbye ended the process at once, skipping task shutdown and marking the session as a crash
- A test ran a real web search
- The installed app lacked two modules, so job comparison and related items failed there
- Single requests could push workflow history out of the record

### Earlier work since beta.1

### Added
- Feedback with preferences that apply only after on-screen approval
- Guessed facts marked as such, with confirm, edit and earlier values
- The planner asks a question about an unclear goal and knows your projects
- Presentations (PowerPoint) from an outline; summaries of audio recordings
- A switch per kind of notification; low-disk and unclean-shutdown notices; an Intelligence page
- A repeatable evaluation: `python -m evals.run`

### Fixed
- Guesses were given to the model as confirmed facts
- A step that returned nothing counted as done
- A key written inside a sentence (`token=…`) could be remembered

## [1.1.0-beta.1]

### Added since the last entries
- Connected services (Gmail, Google Calendar and Drive, Outlook, GitHub, Slack, Notion) with access
  levels, approval of every change and a service log
- Briefing with account data, important mail, meetings, priorities, follow-ups, deadlines
- Workspace window: today, services, activity, research, code, documents, workflows, memory, system
- Pause, resume, and finishing interrupted plans; crash records, a health report and diagnostics export
- Upgrade, uninstall and checksum checks in CI; lint, type, security and dependency gates

### Fixed since the last entries
- Packages with published vulnerabilities upgraded; PyPDF2 replaced by pypdf
- Desktop shortcut in a per-user install; old files left after an upgrade; silent uninstall hanging
- A Groq or OpenRouter key from the environment could be sent to another host

### Security
- One gate judges every tool the AI can call: an operation not listed as safe is asked about on screen
  first. A space after an action name, typing through computer settings, running code and blind clicks
  no longer get past it
- Text from web pages, files and tools reaches the model marked as data it must not obey
- Keys, passwords and the app's settings cannot be read, copied or moved by the file tools; renaming and
  unpacking archives stay inside their folder
- API keys are encrypted for your Windows account and taken out of log lines; passwords, PINs and card
  numbers are not remembered
- Phone control's firewall rule admits only your local network, the connection is always encrypted and
  revoking access ends it at once; it no longer changes Windows network settings
- Scheduled game updates run as you, not as SYSTEM; code written by the model to control the desktop is
  no longer executed
- The browser opens only web addresses, and the media player only video and audio files

### Added
- Plans of several steps are recorded as tasks: "task status", "resume task", "skip that step",
  "cancel task", "clear task history". Unfinished ones are offered again after a restart
- Forget one fact or everything, save a copy of the memory, and facts that expire or are marked important
- "Test connection" for the AI provider, the name of who answers in the header, and retries for a busy
  or unreachable service
- The log file records which tools the AI used and how each question on screen was answered, by name
  only
- Live control: one button to share the current window, listen and act, with live pictures for Gemini
- Correct the assistant while it works, by voice or typing; the remaining steps are dropped
- The assistant's own pointer with a speed setting, and Ctrl+Alt+F10 to stop from any app
- Several marks at once, plus underlines, text and free drawings
- Planner screen, tasks and notes, usable by voice, typing and offline
- Reminders can be listed, cancelled and repeated daily, on weekdays, weekly or monthly
- "What's my day?" briefing with reminders, open tasks and weather
- OpenAI, Claude and Ollama know the date and your saved facts, and resume the last conversation
- Verified key presses, shortcuts, double-click, right-click, copy and paste
- Live words: what you say and what the assistant answers appear while they are being spoken
- Live bar above any app with the words, the current step, what is shared, pause, stop and
  permission questions. It shrinks to the orb and keeps its place
- A thin frame around the window or screen that is being shared
- Home screen with a greeting, the next reminder, open tasks and things to try, and a short opening

### Changed
- A result whose check was already true before the action is reported as done but not confirmed, and
  such a browser click is not made
- A step is tried again only when nothing was attempted
- Asking for code to be built writes the program and asks before running it. A failed run is reported,
  not rewritten and run again on its own
- The developer agent writes each project to a new folder and starts only Python and Node programs
- Help with an error on the screen reads only the window you share
- New main window: conversation, message box and one lit line whose shape shows listening, thinking,
  speaking and acting; the voice pane, settings, memory and all questions open inside the window
- First start in plain words: enter a Gemini key, choose another provider, or go on without one
- Control from the phone rebuilt on the same design: live words, talk button, task steps, pause, stop, files
- The orb is a glass sphere, and the app has a new icon to match
- Command bar (Ctrl+F9), on-screen marks, AI provider, privacy and planner dialogs redesigned
- Command bar suggests routines, window commands and recent requests; Enter still runs exactly what you typed
- "Reduce motion" now covers everything that moves
- "System" appearance follows Windows at once, and title bars have the colour of their window

### Fixed
- Converting, resizing and the other document results no longer replace an earlier file of the same name
- Phone: answers were shown as your own words, its microphone was never heard, typed requests were lost
  without Gemini, "stop" stopped nothing, and a lost connection stayed lost
- Phone control works in the installed app. When another program uses its port, the panel says so; before,
  that ended the voice session as well
- "Stop" left the microphone open; the voice sample could get stuck; the camera had no picture on screen
- The Gemini key was not found by web search and screenshots, and could not be changed later
- Offline voice ignored a newly chosen microphone and never used the larger speech model
- Requests typed before the connection stands get an answer instead of silence
- The chosen colour was lost after a restart; "Start with Windows" did not always start
- On a laptop with a small or scaled screen the message box lay behind the taskbar, and a dialog could be
  taller than the screen
- Crashes while closing the app or a dialog
- Saying "stop" now works while a voice task is running; it was only heard afterwards
- Esc twice also silences the voice, and allows a full second between presses
- Two reminders for the same minute no longer replace each other
- Reminder text keeps its apostrophes, ampersands and emoji, and is never run as code
- Pressing Apply after "Stop sharing" no longer switches screen sharing back on
- On-screen marks and action highlights now appear on PCs where Qt names the screen after its model
- A damaged or half-written settings, memory or routines file is kept aside instead of being lost
- Stop on an answer that had already arrived no longer swallows the next one
- A microphone or speaker that goes away is reported, and replaced where possible
- Failures reach the log file in the installed app

## [1.0.0] - 2026-10-03

### Added
- Gemini Live voice assistant
- Modern PyQt6 interface
- Right-side voice interaction panel
- VoiceOrb visualization
- Microphone input meter
- Interrupt-to-talk
- Windows automation
- System controls
- Reminders
- System tray
- Start-with-Windows support
- Single-instance handling
- Windows installer
