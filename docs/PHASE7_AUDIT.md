# Phase 7 audit

Read from the code at `8876c54` (after Phase 6), before any change.

## Already there

| Area | What existed |
| --- | --- |
| Screen | Four sharing scopes, app and private-window exclusions, password redaction, change detection, pictures of the current window only, a frame around what is shared |
| Computer use | Observe → validate → risk → approve → act once → verify; timeouts, stop/pause, retry only before anything happened, repeat only after asking, task history, ambiguity never clicks |
| Voice | Gemini Live, offline voice, wake word, push to talk, interruption, configurable Gemini voice |
| Documents and media | PDF, DOCX, XLSX, PPTX, CSV, text, code, images; search, ask with quotes, compare; audio summary; video transcription |
| Providers | Gemini, OpenAI-compatible, Claude, Ollama; retries; health check |
| Safety | On-screen approval, outside-data marking, private-result rules between agents, redacted audit logs |

## Gaps found

| Gap | Severity | Done in Phase 7 |
| --- | --- | --- |
| Text read from the screen by `desktop_agent` in a plan could be put into a web search | Medium | Yes |
| `screen_find` pictured the whole desktop. Unreachable: the dispatcher refuses it | Low (defence in depth) | Yes |
| No reading of errors, warnings or dialogs without a picture | Medium | Yes |
| A new error dialog after an action could still count as success | Medium | Yes |
| No pause, no record of what was looked at | Medium | Yes |
| No memory of problems met in an app | Low | Yes, approved notes |
| No second provider when one is down; no usage counts | Low | Yes, for background work |
| A picture could be sent to a local model that cannot see | Low | Yes |
| Video could not be summarised in one step | Low | Yes |
| Wake sensitivity fixed | Low | Yes |
| Wake phrase fixed to "Hey Jarvis" (the bundled model) | Low | No |
| No confidence score on controls: a name matches exactly or the user is asked | By design | No |
| No OCR engine of its own; text in pictures is read by the chosen AI | Low | No |
| App and whole-desktop scopes give controls only, no picture | By design | No |
