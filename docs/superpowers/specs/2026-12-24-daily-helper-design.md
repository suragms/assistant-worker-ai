# Daily helper: design

**Status:** approved in conversation, 2026-12-24.

**Why:** the assistant can already talk and operate the PC. This makes it something to rely on all
day: it knows the date and the user, keeps their list and reminders, and can say what the day holds.

## What gets built
1. **Same memory for every AI.** OpenAI, Claude and Ollama receive the date, time, user name and
   saved facts, and resume the last conversation after a restart. The user can clear that history.
2. **Reminders** can be listed, cancelled and repeated (daily, weekdays, weekly, monthly).
3. **Tasks and notes**, by voice, typing or a Planner screen where they can be added and edited.
   Stored on this PC and usable offline.
4. **Daily briefing:** "What's my day?" gives reminders, open tasks and weather.
5. **PC control:** key presses, shortcuts, double-click, right-click, copy and paste, using the same
   confirmations and result checks as today's actions.

**Not now:** calendar and email (they need account sign-in). **Must not change:** existing screens,
settings and safety confirmations.

## Approaches
- **Extend this app (chosen):** one local planner store used by the AI tools, offline commands and screen.
- **Plugin:** less intrusive, but plugins have no offline commands and no screen.
- **New app:** discards working voice, safety and packaging.

## Builder's calls
- A conversation resumes only with the provider, server and model it was held with, so a local Ollama
  chat is never sent to a cloud service. Only the words are kept, not tool results or pictures.
- Reminders still fire through the operating system, so they work while the assistant is closed.
- Monthly reminders accept days 1-28; later days do not exist in every month.
- Weather uses Open-Meteo (no key), only when a briefing is requested and a home city is saved.
- An unclear request (no time, two matches) gets a question, never a guess.
- A damaged planner file is set aside, never overwritten.
