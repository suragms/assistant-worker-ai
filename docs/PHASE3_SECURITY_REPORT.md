# Phase 3 security report

This covers what Phase 3 added. The earlier surfaces are in `PHASE2_SECURITY_REPORT.md`. It was
done by the author of the code, with tests; it is not an independent audit or a penetration test.

## Rules that hold

- Only the on-screen **Allow** button approves. Text from a page, file or model cannot.
- Every new tool goes through the gate. A tool or plugin the gate does not know asks first.
- A provider's answer cannot add tools, agents or permissions.

## Threats checked

| Threat | What stops it | Tested in |
|---|---|---|
| An agent sends, deletes or publishes | No agent holds those operations | `test_phase3_security.py`, `test_agents.py` |
| Agents start more agents or workflows | No agent holds `agent_team` or `workflows` | `test_phase3_security.py` |
| Text read in one step chooses a later target or command | It may only fill content fields, and never the tools that read text as an instruction | `test_phase3_security.py`, `test_agents.py` |
| Something makes the assistant schedule itself | Saving a schedule asks on screen | `test_workflows.py` |
| A workflow file edited by hand | Steps are checked again at every run | `test_phase3_security.py` |
| Nobody is there to approve a scheduled step | It is not run, and the steps after an approval step are skipped | `test_workflows.py`, `test_agents.py` |
| A research address points at this PC or the home network | Refused, redirects included; the connected address is checked when no proxy is set | `test_research.py` |
| A repository whose settings run programs | No git command is run in it | `test_coding.py` |
| Code changes or tests without consent | The diff is shown before writing; tests and git commits, branches and pushes ask | `test_coding.py` |
| Keys reach a project's tests | Environment variables that look like keys are removed | `test_coding.py` |
| Secret files read by the coding tool | Refused, as is anything outside the project | `test_coding.py` |
| Email sent without the user | There is no send: a draft is opened or saved | `test_agents.py` |
| Notification flood | Quiet hours, four an hour, repeats dropped, one switch | `test_workflows.py` |

## Found and fixed during this review

1. Text from an earlier step could be placed in `computer_settings`' description, which the tool
   reads as the action to take.
2. A model could save a scheduled workflow without a question.
3. An allowed action that ran for more than three minutes was reported as unanswered.

## Remaining risks

- A plan you asked for can put text from your documents into a web search query (for example,
  "look up the error in my log"). The query goes to the search service.
- Running a project's tests runs that project's code with your account. The question says so.
  Removing key-like environment variables does not stop the code reading your files.
- Behind a proxy, research can only check the address it looks up itself, not the one the proxy
  connects to.
- Research, documents and coding send the relevant text to your chosen AI provider. Reading the
  text in a picture sends the picture.
- Data files in the user folder are not encrypted. Anyone using your Windows account can read them.
- Quote checking shows that a source contains a sentence, not that the sentence is true.
- Remote phone control, plugin sandboxing and network settings were not re-reviewed: Phase 3 did
  not change them. Plugins still run as ordinary Python with your account's rights.
