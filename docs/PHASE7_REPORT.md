# Phase 7 delivery report

Branch `feature/phase7-multimodal-computer-intelligence`, from `8876c54`. Not merged.

## 1. Initial audit
[PHASE7_AUDIT.md](PHASE7_AUDIT.md). The screen sharing, verified automation, voice, document and provider
layers already existed, so this phase joined and hardened them.

## 2. Multimodal architecture
A spoken question about the screen now reaches Gemini with both the window picture and what its controls
say (`screen_insight.with_question`, marked as outside data). Documents, audio and video keep their own
tools; there is no single pipeline that takes every kind of input at once.

## 3. Screen intelligence
`core/screen_insight.py`: kind of app, error messages, warnings, dialogs, buttons, and new errors between two
looks, from the controls, with no AI. `desktop_agent` `diagnose`. Pause, and a list of this run's looks.

## 4. Computer use
A new error message after an action makes the step "unverified", so a plan stops and does not repeat it.
Fixed: `ClickPoint` and drawn marks measured positions from the outer window frame while the picture shows
only the inside, so they landed low by about the title bar's height.

## 5. Voice
Wake-word sensitivity (three levels). Continuous conversation, interruption and follow-up already existed.
The wake phrase is still "Hey Jarvis".

## 6. Visual memory
Short notes about an app, saved only after you allow each on screen, shown with the next diagnosis, listed
and removable in Workspace → Screen. No pictures, no window titles. Interface layouts are not learned.

## 7. Documents and media
Video can be summarised from its speech (needs `ffmpeg`). Reading, search, questions, comparison and audio
summaries already existed.

## 8. Provider routing
An opt-in second provider for documents, research and planning; a picture is refused for an Ollama model
that lists no `vision`; daily counts of requests, failures and reported tokens. The live conversation does
not switch provider, and no money amounts are estimated.

## 9. Interface
Workspace → Screen; second-provider choice under AI provider; wake sensitivity under Microphone and speakers.
Voice activity, task progress and approval notices already existed.

## 10. Privacy and security
- Fixed: a plan could put text that `desktop_agent` read from the screen into a web search.
- Hardened: `screen_find` now pictures only the shared window. It was already refused by the dispatcher, so
  nothing was sent; one commit message on this branch words it as if it had been.
- Pause stops all looking and drops a picture waiting to be sent.

## 11. Measurements
| What | Result | Where |
| --- | --- | --- |
| Read the controls of a small real window | 14 and 24 ms | two Windows CI runs |
| The same with a picture | 11 and 20 ms | two Windows CI runs |
| Describe 240 controls | 0.20 ms median of 200 | Linux container |
| Find new errors among 240 controls | 0.12 ms median of 200 | Linux container |

Not measured: AI vision and voice latency (no keys), desktop action accuracy across real applications,
memory use, recovery success rate, OCR (no engine of its own).

## 12. Test results
At commit `ed7ab80`:

- Windows (CI, real windows enabled): 1381 passed, 2 skipped. The installer job passed.
- Quality workflow (lint, types, security, dependency audit, next Python): passed.
- Linux container: all pass except `test_offline_intent_routing_and_confirmation_gate`, which expects
  Windows and passes there.

An earlier version of the real-window test passed while the point mapping was wrong, because it used the same
formula as the code. It now finds the button's own pixels inside the picture.

## 13. Known limitations
- Error detection is by English words in control names. Programs that draw their own text show none.
- An app that shows a harmless message containing "failed" or "error" right after an action stops the plan.
- No confidence score on controls: exact names, or you are asked.
- Video summaries cover speech, not what is shown.
- Use cases are not run end to end against a live AI. What tests cover, with fake services or fake windows:

| Use case | Covered by |
| --- | --- |
| A coding | screen diagnosis and code inspection, separately |
| B browser | research and web search tests |
| C desktop | diagnosis, verified actions; a real window on Windows |
| D meeting | recording summary |
| E documents | comparison of two files |
| F project | project progress from git and tasks |
| G voice | project and priority tools; speech itself is not tested |

## 14. Remaining work
Try it with real keys and a microphone on your PC; a chosen wake phrase; pictures for application and desktop
scopes; pause on the live bar; error words in other languages.
