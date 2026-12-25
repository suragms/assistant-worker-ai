# Live interface: one lit line

The user asked for a modern assistant interface with live interaction and a proper opening,
and asked for the research and the choice to be made for them.

## Why

Voice works today, but the window does not show it. The words appear only when a turn is over,
"Ready when you are" stays on screen while the assistant is speaking, controls sit in five
places, and the first screen says "INITIALISATION REQUIRED". The floating card, the part a
user sees while working in another app, is a grid of buttons.

## What current assistants do

| Product | Taken | Left out |
|---|---|---|
| Gemini Live (2026) | Slim floating bar, wave in the middle, controls at the sides, captions, shrinks to a circle | A glow that only decorates |
| ChatGPT voice | Live words in the same conversation, a draggable orb on the desktop | A separate voice screen |
| Siri in macOS 27 | One place to ask, the answer opens where you asked | A system-wide shortcut other apps already use |
| Gemini for Windows | A small window over any app | Forgetting where the user put it |
| Voice UX guides | Every state has its own shape, also when still; microphone and stop always visible | One animation for both speakers |

## Approaches

1. **New main window only.** Least work, but the user is usually in another app when the
   assistant listens or acts.
2. **Floating bar only.** Good for live control, but leaves the first impression and the
   typed conversation as they are.
3. **One lit line on both (chosen).** The orb already has a glowing horizon that carries its
   state. Let that line run out of the orb and become the one live signal on every surface.
   More work than the others; it gives one thing to learn, and it belongs to this app.

## The line

It shows the last second of sound, moving towards whoever takes it in.

| State | Moving | Still (reduced motion) |
|---|---|---|
| Listening | Ripples run into the orb, as loud as the voice | Short ripples, tallest far from the orb |
| Speaking | Swells run out of the orb | Long swells, tallest at the orb |
| Thinking | Flat, a bead of light travels along it | Bead at one third |
| Acting | Warm bead; in a task the line fills step by step | Filled part and step marks |
| Ready | Nearly flat | Flat |
| Microphone off | Flat and grey, slash in the orb | Same |
| Offline, error | Dashed; broken with a gap | Same |

Cool accent: the user is speaking or the assistant is looking. Warm amber: the assistant is
speaking or acting. The state is always written in words as well.

Everything else stays quiet: no other animation, no glow, sentence case, nothing under 9 pt.

## Surfaces

- **Live bar** (over any app): one row of text (state, live captions up to three lines, or
  "Step 2 of 4"), what is being shared, then orb, line and round buttons for microphone,
  screen, typing, pause during a task, and stop. Questions that need permission are asked
  here with Allow and Cancel. It shrinks to the orb, remembers its place, and never takes
  the keyboard. Opening: the orb appears, rolls aside and draws the line behind it, 300 ms.
- **Main window, nothing said yet:** orb on a line that crosses the window, a greeting with
  the saved name, the next reminder and open tasks, three things to try. Launch: the line
  draws itself, the orb lights, the words settle, under one second; typing works at once.
- **Main window, conversation:** the line moves down and becomes the edge between what was
  said and what comes next. The user's words sit in a bubble on the right, the assistant's
  are plain text on the left, and both appear while they are being spoken.
- **Composer:** grows with the text; microphone, shared screen, live control, stop and send
  in one row.
- **Voice pane:** voice, volume and devices, opened from the header, closed by default.
- **Sharing frame:** a thin line around the shared window, cool while the assistant looks,
  warm while it acts. Click-through and left out of its own pictures.
- **First run, settings and pop-ups:** plain wording, both themes, one set of controls. Title
  bars take the colour of their window and carry no name, as each window has it as a heading.
- **Phone page:** the same conversation and the same line. The orb sits in the middle of the
  line, within reach of the thumb, and is the talk button; pause and stop appear at its sides.
  Ordinary requests instead of WebSockets, which Safari may refuse for a computer that made
  its own certificate. Permission is never given from the phone.
- **Icon:** the orb with its lit horizon, from 16 to 256 pixels.

## Limits

- No new dependency, no bundled font, QPainter only.
- Timers stop when a surface is hidden or at rest; the frame rate comes from the resource
  governor.
- "Reduce motion" shows the end state at once.
- Permission stays a press by a person. The assistant acts only inside the shared window, so
  it cannot press Allow itself.
- Existing names on the window and controller objects stay, because other modules and tests
  use them.

## Left to the builder

Sizes, easing and exact wording, judged on rendered pictures in both themes.
