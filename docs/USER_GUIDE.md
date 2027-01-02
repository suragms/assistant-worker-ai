# Assistant Worker user guide

Version 2.0.0-beta.1, Windows 10 and 11 x64. Until 2.0.0 the app was called Assistant Worker.

## Install

1. Download `AssistantWorker-Setup-<version>.exe` and `SHA256SUMS.txt` from the release.
2. Check the file: `Get-FileHash .\AssistantWorker-Setup-<version>.exe -Algorithm SHA256` must print
   the value in `SHA256SUMS.txt`.
3. Run it. It installs for your account only and needs no administrator rights. The installer is not
   code-signed, so Windows SmartScreen warns: **More info → Run anyway**, only after step 2.

**Upgrade:** run the newer installer over the old one. Settings, memory, reminders and connections
are kept. Plugins in the program's `_internal\plugins` folder stay.

**Uninstall:** Windows Settings → Apps. You are asked whether to delete your data too; the default is
to keep it. To end access to connected services, disconnect them first.

## First run

A short setup guide follows the first start: this PC, the AI provider, microphone, screen, a folder
you work in, privacy and a health check. Every step is optional; open it again from
**Workspace → Settings**.

The first start asks for a Gemini API key, lets you choose OpenAI, Claude or Ollama instead, or go on
without one (desktop commands, reminders and the planner still work). **Settings** has everything
that is set up once; **Test connection** checks a key before you save it.

| Folder under `%LOCALAPPDATA%\AssistantWorker` | What |
|---|---|
| `config` | settings; API keys encrypted for your Windows account |
| `memory` | what the assistant remembers about you |
| `logs` | the app log and native crash records |
| the folder itself | planner, projects, research, workflows, connections (encrypted) |

## Features

Conversation by text or voice, a planner with reminders, memory you can read and wipe, work on code
and documents, web research, background plans, saved workflows, connected services, and control from
your phone. The sidebar pages (called **Workspace** below, also a window of their own with Ctrl+Shift+W) show your day, services, running work and system health.

## Finding your way, and Malayalam
The sidebar holds the 14 places; the ☰ button folds it to icons. The search box in the top bar finds
places and actions. **English | മലയാളം** in the top bar switches the interface at once; the choice is
kept. Settings → Language also sets the language of replies, of what you speak and of the spoken
voice, each on its own. Without an AI provider, only a fixed set of Malayalam commands is understood,
such as "ഡൗൺലോഡ്സ് തുറക്കൂ". Offline voice recognition needs Whisper for Malayalam. Read permission
questions carefully: some details in them stay in English.

## Voice

- **Cloud voice** uses Gemini Live and needs a Gemini key.
- **Offline voice** uses Vosk and Windows SAPI: Settings → Offline voice and models, download a model.
- Ctrl+Space talks, Ctrl+M or F4 mutes, Escape interrupts. **Push to talk** in Settings keeps the
  microphone closed until you hold the shortcut shown there.
- "Stop talking when I speak" (Workspace → Settings) works best with headphones.
- The wake word is not part of the installed app.

## Desktop automation

Screen sharing starts **off**. Choose what to share under AI provider, screen and privacy, and list
windows never to share. **Start live control** lets the assistant work in the shared window with its
own pointer. Stop it with the Stop button, Esc twice, or Ctrl+Alt+F10. Deleting, sending, running
programs and anything not on the safe list asks on screen; only the button allows it. Some apps
(running as administrator, or without accessibility information) cannot be controlled.

## Browser automation

Opening a page or searching uses your own browser. Clicking and typing use a browser the assistant
drives, which has its own session. It opens web addresses only, does not fill password fields, and
asks before actions that submit something. In the installed app, a browser such as Chrome or Edge
must already be on the PC.

## Connected services

[Setup for each service](INTEGRATIONS.md) and [workflow examples](WORKFLOWS.md).

## Feedback, preferences and memory

Say what went well or badly, by voice, by typing, or in **Workspace → Intelligence**. If a lasting
preference is suggested (for example "keep answers short"), it does nothing until you approve it there.
Nothing is used to train an AI model.

In the memory panel a fact the assistant guessed is marked **A guess, not confirmed**. Press **That’s
right** to confirm it, or **Edit** to correct it; the last three earlier values are shown.

**Workspace → Settings** turns each kind of notification on or off. "Make a presentation about…" saves a
PowerPoint file you can check before sharing; "summarise this recording" transcribes it first, which
needs a Gemini key.

## Health, errors and improvement

Workspace → **Health**, or ask ("check your health", "explain this error").

- **Check now** lists what works and what to do about what does not. **Repair data files** sets damaged
  files aside; it deletes nothing you stored.
- **Explain an error** separates what the message shows from what might be behind it.
- **Improvement** shows steps that keep failing or are slow. A proposed workflow change happens only
  when you allow it, and **Roll back** restores the version before.
- For a code project, ask to scan it, to find untested files, or to run the tests twice. A change on
  the main branch is written on a new branch.
- Settings → AI provider can limit requests per day. Live voice is not counted.

## Tools, history and time limits
- "What can your tools do?" lists each built-in tool, what it asks before doing and how it last ran.
- "Show your history" lists what was run: names, outcome and time, never what you asked or what came back.
  Single requests and workflow steps are both there.
- A tool that only looks something up is given up after 60 to 300 seconds, so a stuck lookup does not stall
  the conversation. A change is never cut off.
- Saying goodbye now closes the app the same way as Quit in the tray menu.

## Decisions, meetings and shared workflows
- "Help me choose between ..." lists options, risks and a recommendation. Facts are shown apart from
  assumptions, and nothing is decided until you say so. The **Decisions** page keeps them.
- Add a transcript and ask for its action items. They go on your task list only after you say yes on screen.
- **Workflows → Export** writes a workflow to a file; **Import a file** adds one, without its schedule.
  An imported workflow is checked like your own and replaces nothing.
- "Find duplicate files in my downloads" lists identical files. It moves and deletes nothing.
- The **Team** page shows what each specialist agent may do.

## Tasks, updates, backups

- **Workspace → Activity:** progress of background work, pause, resume, stop, **Retry** for a task
  that failed or was stopped, **Save report**, and how earlier tasks ended.
- **Workspace → About:** **Check for updates**. Nothing is checked unless you press it. Installing
  verifies the download against the release checksum and backs up your data first.
- **Workspace → Privacy:** what is on and what is kept, permission history, and backups: back up
  now, choose a backup to preview, restore it (replaces what the backup holds; what was there is backed up first), or back up
  every day or week. Keys are never in a backup, and it opens only for your Windows account.

## Privacy and security

- With a cloud AI provider, what you say or type, shared screen content and what tools read are sent
  to that provider. With Ollama on this PC and offline voice, the model and speech stay local;
  web search, weather and connected services still use the network.
- Keys and service sign-ins are encrypted for your Windows account. That does not protect them from
  programs running as you.
- Text from web pages, mail and files is marked as data the model must not obey. That lowers the risk
  of hidden instructions and cannot remove it. Read the on-screen question before allowing.
- **Workspace → System → Save diagnostics** writes states and error lines with keys, addresses and
  your name removed. Read it before sharing.
- Details and limits: [SECURITY.md](../SECURITY.md), [connected services](PHASE4_SECURITY.md).

## Troubleshooting

| Problem | What to do |
|---|---|
| Anything | Workspace → System: check health and the AI provider, then save diagnostics |
| The app does not start | Look in `%LOCALAPPDATA%\AssistantWorker\logs` (`assistant_worker.log`, `native_crash.log`) |
| No answer | Test connection; check the key, the model name and your network |
| No voice | Check microphone and speakers in Settings; in Windows allow desktop apps to use the microphone |
| "Screen off" or "protected" | Turn on current-window sharing and check your exclusions |
| A file was "damaged" | The old copy is beside it, named `.damaged-…` |
| Phone cannot connect | Same network, accept the certificate warning, ports 8000 and 8001 free |
| Update check fails | It needs `api.github.com`; or download from the releases page |
| A backup will not open | It opens only for the Windows account that made it |
| Old "Assistant Worker" shortcut left over | Delete it; the installer removes the ones it made |
| A service problem | [Service troubleshooting](INTEGRATIONS.md#troubleshooting) |

## Frequently asked questions

**Does it work without the internet?** Desktop commands, planner, reminders and offline voice do.
Answers need a cloud provider or Ollama.

**Can it send mail or buy things by itself?** It sends only from a connected account, after your yes
on screen. It makes no purchases.

**Where is my data?** On this PC, in the folder above, apart from what is sent to the providers and
services you set up.

**Does it update itself?** Not by itself. It checks when you press the button, and installs when you
press again.

**Why did it ask again for my key after I went back to an older version?** Older versions cannot read
encrypted keys.
