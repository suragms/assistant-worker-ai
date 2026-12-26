"""Who the agents are and what each may do.

An agent is a job description and a list of tool operations. It has no way of its own to act:
the orchestrator calls the app's tools for it, so the permission gate applies to every one.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Agent:
    name: str
    does: str
    tools: dict  # tool -> the operations it may use; empty: the tool has no operations


def _agent(name: str, does: str, **tools) -> Agent:
    return Agent(name, does, {tool: frozenset(ops.split()) for tool, ops in tools.items()})


AGENTS = {agent.name: agent for agent in (
    _agent("research", "Looks things up on the web and reports what sources say",
           research="start", web_search="", weather_report="", documents="search ask summarize read latest compare",
           write=""),
    _agent("coding", "Inspects and changes code projects", coding="inspect search errors test dependencies task git_status "
           "git_diff review", write=""),
    _agent("browser", "Opens and reads web pages in the browser",
           browser_control="go_to search new_tab get_text get_url scroll back"),
    _agent("desktop", "Opens apps and changes computer settings", open_app="",
           computer_settings="", desktop_agent="observe plan", desktop_control="windows list"),
    _agent("files", "Finds, reads and organises files", file_controller="list find info read largest disk_usage "
           "create_file create_folder move copy rename", documents="latest add list", organize_downloads=""),
    _agent("email", "Drafts email; it never sends it", email_draft="draft read", write=""),
    _agent("calendar", "Keeps events, reminders and tasks", calendar_events="add list upcoming", reminder="",
           planner=""),
    _agent("data", "Analyses tables, spreadsheets and documents", documents="read tables export_table ask summarize",
           file_processor="info stats filter sort analyze convert", write=""),
    _agent("memory", "Finds what was said, saved or decided before", recall="", projects="list use search conversations"),
    _agent("planning", "Turns a goal into steps, asks the user to approve, and writes up results", planner="",
           write="", approval="", briefing=""),
    _agent("security", "Checks a plan against what each agent is allowed to do; it acts on nothing"),
    _agent("system", "Reports on the computer and the app's background work", system_status="",
           background_tasks="status"),
)}

# What each tool's operation parameter is called, where it is not "action".
OPERATION_KEY = {"web_search": "mode"}


def operation(tool: str, parameters: dict) -> str:
    return str(parameters.get(OPERATION_KEY.get(tool, "action")) or "").strip().lower().replace(" ", "_")


def may(agent: str, tool: str, parameters: dict) -> bool:
    found = AGENTS.get(agent)
    if found is None or tool not in found.tools:
        return False
    allowed = found.tools[tool]
    return not allowed or operation(tool, parameters) in allowed


def describe() -> str:
    lines = []
    for agent in AGENTS.values():
        tools = "; ".join(f"{tool}({', '.join(sorted(ops))})" if ops else tool for tool, ops in agent.tools.items())
        lines.append(f"{agent.name}: {agent.does}." + (f" Tools: {tools}" if tools else ""))
    return "\n".join(lines)
