# Changelog

All notable changes to Assistant Worker will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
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
