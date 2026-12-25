# Phase 2 security report

Branch `feature/phase2-autonomous-intelligence`, started from `main` at `66ee9b8`. `main` still has
every finding until the branch is merged. Findings, evidence and fixes in detail are in the
[security audit](PHASE2_SECURITY_AUDIT.md).

## Result

| Severity | Found | Fixed | Accepted for now |
|---|---|---|---|
| Critical | 7 | 7 | 0 |
| High | 12 | 12 | 0 |
| Medium | 10 | 8 | 2 (camera on request, SEC-22; model downloads without checksum, SEC-23) |
| Low | 1 | 1 | 0 |

## How it was checked

Tests with stand-ins for the model, the screen, windows, the registry and the network, run on Linux
and on a Windows runner (see the [test report](PHASE2_TEST_REPORT.md)). **Nothing was tried against a
live model, and no person tried it on a real Windows desktop.** This was not a penetration test.

## By threat

| Threat | What protects now | What remains |
|---|---|---|
| Prompt injection | Tool, web and file results are wrapped in markers with a random boundary and the model is told never to obey them; questions on screen are announced outside the markers | A model can still be fooled. This lowers the risk and cannot rule it out |
| Malicious web pages | The same wrapping; the browser takes `http` and `https` only; page actions are checked | Opening a page runs without a question, so a fooled model could put information into an address |
| Malicious documents and archives | The same wrapping; an archive is extracted whole or not at all, and nothing leaves its folder | As above |
| Credential exposure | Keys encrypted with Windows DPAPI; taken out of log lines; key and password files refused by the file tools; recognised secrets not remembered | DPAPI does not protect against programs running as you. A copy left where an earlier version kept settings is not touched. A secret in an ordinary file or worded another way is not recognised. Console output in development is not filtered |
| Unauthorized application control | One gate asks unless an operation is listed as safe; only a button on screen allows; blind clicks and drags refused; keys return to the intended window or are not sent | Scrolling, pointer moves and familiar shortcuts run at once |
| Sensitive screen capture | Sharing starts off; password fields and private windows are excluded (existing); screen debugging now follows the same rules | The exclusions are heuristics |
| Arbitrary command execution | Running code asks and shows the file; `open_app` asks for anything that is not an app's name; the developer agent stays in its project and asks before installing; generated desktop code is gone; a browser name can no longer start other programs | What you allow runs with your rights. The question shows the file that runs, not what it imports; installed packages run their own install scripts |
| File-system traversal | A rename takes a plain name; archive members, project files and result file names stay inside their folder | `file_controller` stays under the user folder. The document and code tools can read any path other than the key and password places |
| Symlinks and junctions | Paths are resolved before the folder and secret checks; `desktop_agent` refuses links, junctions and network paths for changes (existing) | A link swapped between the check and the use is not defended against |
| Network access | Phone control admits only the local network and never runs unencrypted; provider requests do not follow redirects (existing); wallpaper downloads are `https` images only | Browser and web tools reach any site |
| Plugins | A plugin call asks unless the plugin says it may run without asking; an unclassified tool is not loaded until allowed | Plugins are trusted Python with your rights. There is no sandbox |
| Remote phone access | One-time keys and a guess limit (existing); TLS required; revoking ends sessions; narrow firewall rule; the network type is never changed | The certificate is self-signed. There is no sign-out button on the computer; closing the app signs phones out. The macOS and Linux firewall steps are unchanged |
| Sensitive data in logs | Keys are removed from finished log lines; the history of tools and answers holds names only; failures are logged without the text that could quote your files | Errors from sound devices and the connection are logged with their text |
| Data sent to the AI provider | The memory block leaves out private values; screen content is sent only while sharing is on; the connection test sends nothing you said | What you say, type or share goes to the provider you chose |

## The brief's requirements

| Requirement | State |
|---|---|
| Treat web and document content as untrusted | Done |
| Separate instructions from observed content | Done, by marking. Not tried against a live model |
| Untrusted content must never approve actions | Done: approval comes only from a button; model-supplied `approved` fields are rejected |
| Never expose keys to model-visible logs | Done |
| Strict authorization and confirmation for high-risk actions | Done: one gate, plus the desktop agent's own risk check |
| Visible permissions | Partly: the shared screen is shown, and each question shows what will happen. There is no single page listing what each tool may do |
| Secure defaults | Done: unlisted operations ask, screen sharing starts off, phone control starts only on request |
| Auditable action history | Partly: the log file records tool names, operations and answers; plans are recorded as tasks. There is no screen for browsing this history |

The existing order of observe, validate, classify, approve, act, verify was kept, and verification
became stricter: a check that was already true no longer counts.

## For the person using this app

- If the assistant was ever run as administrator, a game-update task created then runs as SYSTEM and
  stays until you delete `AssistantWorker_GameUpdater` in Task Scheduler.
- Keys are encrypted at the first start of this version. An older version will ask for them again.
