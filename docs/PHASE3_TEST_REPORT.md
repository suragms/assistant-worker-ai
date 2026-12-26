# Phase 3 test report

## Results

The code measured is commit `487d679`. Commits after it change documentation only.

| Run | Passed | Skipped | Failed |
|---|---|---|---|
| Start of the work (`main`, `3f64dbd`), Linux | 895 | 19 | 1 |
| Branch, Linux | 1088 | 19 | 1 |
| Branch, Windows runner ([run 51916646460](https://github.com/suragms/assistant-worker-ai/actions/runs/51916646460)) | 1106 | 2 | 0 |

The same Windows run built the app and the installer, installed it and checked that it starts.
The build's self-check now runs each new tool, so a module left out of the build fails it.

- **Linux:** offscreen Qt, a temporary user folder. The app targets Python 3.11.
- **The one Linux failure** is
  `test_hybrid_mode.py::test_offline_intent_routing_and_confirmation_gate`. It needs
  `os.startfile`, which only Windows has, and fails the same way on `main`.

An earlier Windows run had four failures, all caused by one new test file switching the whole
run to an offscreen display. Linux did not show it because it already runs that way.

## Real and stand-in

| Area | Exercised for real | Stand-in |
|---|---|---|
| Coding | Git repositories, test runs, a push to a local remote | The AI's replies |
| Documents | PDF, Word, Excel, CSV, text files | The AI's replies, including reading pictures |
| Research | Report building, quote checking, address refusal | The web pages and the AI's replies |
| Agents and workflows | Planning checks, the gate, the on-screen question, jobs | The plan the AI returns, and most tools |
| Streaming and barge-in | Parsing, sentence splitting, the decision to stop | The provider's stream, microphone and speech |
| Workspace | The real window over the real stores; pictures checked by eye on Linux | Folder and file pickers |
| Email, calendar | Draft and `.ics` files | No mail program is opened in tests |

## Not tested

- No call was made to OpenAI, Claude, Gemini or Ollama.
- Barge-in with a real microphone and speaker, and whether it hears its own voice.
- The new features clicked through by a person in the installed app on a Windows desktop.
- A schedule firing over several real days.

## New test files

`test_agents`, `test_barge_in`, `test_coding`, `test_documents`, `test_jobs`, `test_knowledge`,
`test_phase3_security`, `test_research`, `test_streaming`, `test_workflows`, `test_workspace`.
No existing test was removed. Two were updated for the new tools and a renamed internal.
