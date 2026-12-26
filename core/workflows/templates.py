"""Ready-made workflows. {topic} and the like are asked for when one is run."""


def _step(tool: str, purpose: str, needs=(), **parameters) -> dict:
    return {"tool": tool, "purpose": purpose, "parameters": parameters, "needs": list(needs)}


TEMPLATES = {
    "daily development briefing": {
        "description": "Today's reminders, tasks and events, and where the current project stands",
        "steps": [_step("briefing", "Gather today's reminders, tasks, events and background work"),
                  _step("coding", "See what has changed in the current project", action="git_status"),
                  _step("write", "Write the briefing", instruction=(
                      "Write a short development briefing for today from these:\n{{s1}}\n{{s2}}"))],
    },
    "check the current project": {
        "description": "Open the current project and look at its latest errors",
        "steps": [_step("coding", "Look over the project", action="inspect"),
                  _step("coding", "Run its tests, after you allow it, and read the errors", action="test"),
                  _step("write", "Say what is wrong", needs=["s2"], instruction=(
                      "Explain the latest errors and the likely cause:\n{{s1}}\n{{s2}}"))],
    },
    "summarize the latest report": {
        "description": "Find the newest document with “report” in its name and summarize it",
        "steps": [_step("documents", "Summarize the newest report", action="summarize", file="latest report")],
    },
    "organize downloaded documents": {
        "description": "Sort documents in Downloads into folders by type, after you allow the list",
        "steps": [_step("organize_downloads", "Sort the downloaded documents")],
    },
    "technology comparison": {
        "description": "Research a technology and write a comparison report; asks what to compare",
        "steps": [_step("research", "Research {topic}", action="start",
                        question="Compare {topic}: what it is, the main alternatives, strengths and limits")],
    },
}
