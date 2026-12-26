# Screen, computer use and providers

## How a question about the screen is answered

1. You choose what to share in **Screen & privacy**. Nothing is looked at while it is off or paused.
2. Windows UI Automation gives the controls of the shared window: names, roles, positions.
3. `screen_insight` reads from them, with no AI: the kind of app, error messages, warnings, dialogs, buttons.
4. For a spoken "what is wrong with this?", a picture of the current window goes to Gemini together with
   your question and that list. The list is marked as outside data, never as instructions.
5. A fix is a `desktop_agent` action: risk is judged from the real control, you are asked when it matters,
   it runs once, and it is verified. If a new error message appears afterwards, the step is not counted as
   done and a plan stops there.

Typed replies through OpenAI, Claude or Ollama get the picture only if you turned live screen pictures on;
they can call `desktop_agent` `diagnose` for the list.

## Privacy

- There is no background recording. A look happens for a request or an action; live pictures are a separate
  switch and send only changed frames of the current window.
- Exclusions (password managers, banking and private windows by default) and password fields are not read.
  These are patterns: add your own sensitive apps.
- **Workspace → Screen**: pause or resume, the looks of this run, notes about apps, today's AI use.
- Pictures stay in memory. One is saved only when you ask for a screenshot.
- Notes keep a sentence, the app's name and the error shown, only after you allow each one. They never keep
  the window title or a picture.

## Computer use

`desktop_agent`: `diagnose` (what is wrong), `observe`, `act`, `plan` (up to 15 steps, `dry_run` to preview),
`remember` and `notes`. Say "stop", "pause" or "take over" at any time. Coordinate clicks without a named
control are refused except `ClickPoint` inside the shared window.

## Voice

Microphone, speakers, Gemini or offline voice, and how readily "Hey Jarvis" wakes it are under
**Microphone and speakers**. The phrase itself cannot be changed. Anything irreversible is confirmed on
screen, not by voice.

## Providers

| Provider | Live voice | Typed and background text | Pictures |
| --- | --- | --- | --- |
| Gemini | Yes | Yes | Yes |
| OpenAI or compatible | No | Yes | If the model can |
| Claude | No | Yes | Yes |
| Ollama | No | Yes | Only if the model lists `vision`, or lists nothing |

Under **AI provider** you may name a second provider for documents, research and planning. It is asked once
when the first is unreachable, times out or is over its limit, never for a wrong key or bad request, and the
answer says so. Your material then goes to that second service. The live conversation does not switch.

Usage counts are what each service reports, by day, for 30 days. Streamed OpenAI-style replies report no
tokens and live voice is not counted. No money amounts are shown.

## Troubleshooting

- "Screen sharing is off or protected": choose Current window, focus it, check exclusions, and see that
  Workspace → Screen does not say Paused.
- No error found although one is visible: the program draws its own text. Ask with a picture instead.
- "cannot look at pictures": choose a vision model or turn live screen pictures off.
- Video summary needs `ffmpeg` installed, and covers the speech only.

## Testing

`python -m pytest` runs the suite with fake screens and providers. On an interactive Windows desktop set
`AW_WINDOWS_TESTS=1` to run the tests against real windows.
