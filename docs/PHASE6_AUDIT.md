# Phase 6 audit

Taken from the code on `main` at `9b69538`, before any change.

| Area asked for | What exists | Gap to close |
|---|---|---|
| Understanding and planning | Model planner over 13 agents, plan review, dependencies, retries of reading steps, checkpoints, approval steps | A vague goal gets a guessed plan instead of a question; a reading step that returns nothing counts as done |
| Agents | `core/agents/registry.py`: research, coding, browser, desktop, files, email, calendar, messaging, data, memory, planning, security, system | None worth a new agent. Monitoring is `system`; security is the plan review |
| Memory | Facts with duplicates, expiry, importance, secrets refused, deletion; projects; conversation notes; optional search by meaning | **Guessed facts reach the model unmarked**; a correction loses the old value; a guess cannot be confirmed or a fact edited in the window |
| Multimodal | Voice, text, images, screenshots, documents, OCR, audio transcription, video audio | No summary of a recording; no presentation output |
| Feedback learning | Repeated-step habit offers only | **No feedback collection at all** |
| Proactive | Briefing, reminders, tasks, events, mail watch, workflow failures, unfinished work, quiet hours, hourly limit | No per-kind switches; no system health alert |
| Voice | Gemini Live turn-taking, speech detection, interruption, push to talk, offline voice | Needs a microphone to judge; no change planned |
| Computer use | UI Automation, observe–act–verify, stop keys | Needs a Windows desktop to judge; no change planned |
| Dashboard | Workspace: today, services, activity, research, code, documents, workflows, memory, system | No view of agents, feedback or notifications |
| Evaluation | Unit and integration tests | No measured datasets |

Constraints that shape the design:

- Anything that changes how the assistant behaves must be approved with a button. Text from a web page
  or mail must not be able to plant a lasting preference.
- No model training. "Learning" means stored, visible, removable preferences added to the prompt.
- Live model quality (intent, plans) can only be measured with a real key, which is not available here.
