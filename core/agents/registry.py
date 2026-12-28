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
    _agent("coding", "Inspects and changes code projects", coding="inspect search errors test test_gaps scan dependencies task git_status "
           "git_diff review", write="", services="list github.repositories github.issues github.pulls github.activity "
           "github.read github.create_issue github.comment"),
    _agent("browser", "Opens and reads web pages in the browser",
           browser_control="go_to search new_tab get_text get_url scroll back"),
    _agent("reviewer", "Reads code and reviews changes; it can alter and run nothing",
           coding="inspect search scan dependencies git_status git_diff review", write=""),
    _agent("qa", "Runs a project's tests and reads what they show; it changes no code",
           coding="test test_check test_gaps errors", write=""),
    _agent("desktop", "Opens apps and changes computer settings", open_app="",
           computer_settings="", desktop_agent="observe diagnose plan", desktop_control="windows list"),
    _agent("files", "Finds, reads and organises files", file_controller="list find info read largest disk_usage duplicates "
           "create_file create_folder move copy rename", documents="latest add list", organize_downloads="",
           services="list google_drive.search google_drive.read google_drive.create_folder google_drive.move "
           "google_drive.rename google_drive.trash"),
    _agent("email", "Reads and drafts email; sending from a connected account asks on screen",
           email_draft="draft read", write="", services="list gmail.search gmail.read gmail.draft gmail.send "
           "gmail.reply outlook_mail.search outlook_mail.read outlook_mail.draft outlook_mail.send outlook_mail.reply"),
    _agent("calendar", "Keeps events, reminders and tasks, here and in connected calendars",
           calendar_events="add list upcoming", reminder="", planner="", services="list google_calendar.list "
           "google_calendar.free google_calendar.create google_calendar.update google_calendar.delete "
           "outlook_calendar.list outlook_calendar.free outlook_calendar.create outlook_calendar.update "
           "outlook_calendar.delete"),
    _agent("messaging", "Reads and writes in Slack and Notion", write="", services="list slack.channels "
           "slack.history slack.search slack.post notion.search notion.read notion.create_page notion.append"),
    _agent("data", "Analyses tables, spreadsheets and documents", documents="read tables export_table ask summarize meeting",
           file_processor="info stats filter sort analyze convert", write=""),
    _agent("memory", "Finds what was said, saved or decided before", recall="", projects="list use search conversations"),
    _agent("planning", "Turns a goal into steps, asks the user to approve, and writes up results", planner="",
           documents="present meeting meeting_tasks", write="", approval="", briefing="", decisions="analyse list show",
           personal="profile progress week goals review_projects related compare_job", productivity="briefing inbox meetings priorities recommend "
           "deadlines follow_ups project"),
    _agent("security", "Checks a plan against what each agent is allowed to do; it acts on nothing"),
    _agent("system", "Reports on the computer, the app's health and its background work", system_status="",
           engineering="health analyse_error history improvements usage tools",
           background_tasks="status"),
)}

# What each tool's operation parameter is called, where it is not "action".
OPERATION_KEY = {"web_search": "mode"}


# Operations that only look. A step using one may be tried again by itself; no other may.
_READING = {
    "documents": "search ask summarize read latest compare tables list meeting", "decisions": "list show",
    "file_controller": "list find info read largest disk_usage duplicates",
    "coding": "inspect search errors test_gaps scan dependencies git_status git_diff review",
    "calendar_events": "list upcoming", "email_draft": "read", "projects": "list search conversations",
    "browser_control": "get_text get_url", "research": "start", "background_tasks": "status",
    "desktop_agent": "observe diagnose", "engineering": "health analyse_error history improvements usage tools",
    "personal": "profile progress week goals review_projects related duplicates compare_job",
}
_ONLY_READS = {"web_search", "weather_report", "recall", "write", "briefing", "system_status"}


def read_only(tool: str, parameters: dict) -> bool:
    if tool in _ONLY_READS or tool == "productivity":
        return True
    if tool == "services":
        from core.integrations import manager
        if not parameters.get("service"):
            return operation(tool, parameters) == "list"
        found = manager.capability(parameters.get("service"), parameters.get("action"))
        return found is not None and found.access == "read"
    return operation(tool, parameters) in _READING.get(tool, "").split()


def operation(tool: str, parameters: dict) -> str:
    if tool == "services" and parameters.get("service"):
        return f"{str(parameters['service']).strip().lower()}.{str(parameters.get('action') or '').strip().lower()}"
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
