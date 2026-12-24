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

### Changed
- Voice orb redrawn as a glass sphere whose horizon line shows listening, thinking and speaking by shape
- Floating voice card, command bar (Ctrl+F9), on-screen marks, AI provider and privacy dialogs redesigned
- Command bar suggests routines, window commands and recent requests; Enter still runs exactly what you typed
- "Reduce motion" now covers the orb, command bar, marks, switches and floating card

### Fixed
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
