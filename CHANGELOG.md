# Changelog

All notable changes to Assistant Worker will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed
- Voice orb redrawn as a glass sphere whose horizon line shows listening, thinking and speaking by shape
- Floating voice card, command bar (Ctrl+F9), on-screen marks, AI provider and privacy dialogs redesigned
- Command bar suggests routines, window commands and recent requests; Enter still runs exactly what you typed
- "Reduce motion" now covers the orb, command bar, marks, switches and floating card

### Fixed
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
