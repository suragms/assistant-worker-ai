"""Ready-made workflows. {topic} and the like are asked for when one is run."""


def _step(tool: str, purpose: str, needs=(), **parameters) -> dict:
    return {"tool": tool, "purpose": purpose, "parameters": parameters, "needs": list(needs)}


TEMPLATES = {
    "review recruiter mail": {
        "description": "Find the recruiter mail that matters, summarize it and suggest replies",
        "steps": [_step("productivity", "Read and summarize recruiter mail", action="inbox",
                        query="recruiter interview job offer role")],
    },
    "plan my day": {
        "description": "Meetings, deadlines and priorities made into a schedule for today",
        "steps": [_step("briefing", "Gather today's events, reminders and tasks"),
                  _step("productivity", "Order what is waiting", action="priorities"),
                  _step("write", "Write the schedule", instruction=(
                      "Make a schedule for today around the fixed events, with the most pressing work first:"
                      "\n{{s1}}\n{{s2}}"))],
    },
    "review repository activity": {
        "description": "Recent commits of the repository you pushed to last, and open issues that involve you",
        "steps": [_step("services", "Read recent commits", service="github", action="activity"),
                  _step("services", "Read open issues", service="github", action="issues"),
                  _step("write", "Point out what is unresolved", instruction=(
                      "List the unresolved issues and what recent work touched them:\n{{s1}}\n{{s2}}"))],
    },
    "summarize project documents": {
        "description": "Find documents about a project and summarize them; asks which project",
        "steps": [_step("documents", "Find and read the documents about {topic}", action="ask",
                        question="Summarize what the documents say about {topic}")],
    },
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
    "daily startup": {
        "description": "Calendar, important mail, open tasks and project activity made into one briefing",
        "steps": [_step("briefing", "Gather today's events, reminders and tasks"),
                  _step("productivity", "Pick out the mail that matters", action="inbox"),
                  _step("personal", "See which projects need attention", action="review_projects"),
                  _step("write", "Write the briefing", instruction=(
                      "Write a short briefing for the start of the day:\n{{s1}}\n{{s2}}\n{{s3}}"))],
    },
    "project review": {
        "description": "Recent changes, open issues and documentation of the current project, as a progress report",
        "steps": [_step("coding", "See what has changed", action="git_status"),
                  _step("productivity", "See commits, open issues and tasks", action="project"),
                  _step("personal", "Check documentation, tests and overdue work", action="review_projects"),
                  _step("write", "Write the progress report", instruction=(
                      "Write a progress report on the current project, with what is unresolved:"
                      "\n{{s1}}\n{{s2}}\n{{s3}}"))],
    },
    "professional opportunity": {
        "description": "Compare a job description with your profile and draft a reply for you to check",
        "steps": [_step("personal", "Compare the job with your confirmed skills", action="compare_job",
                        file="{file}"),
                  _step("personal", "Read what is confirmed about you", action="profile"),
                  _step("write", "Draft a reply for you to check", instruction=(
                      "Give an application checklist, then a short draft reply marked DRAFT. State as the user's only "
                      "what is listed as confirmed; make no promises for them. Nothing is sent.\n{{s1}}\n{{s2}}"))],
    },
    "repository health check": {
        "description": "Look through the current project for problems, its dependencies and uncommitted work",
        "steps": [_step("coding", "Look for visible mistakes", action="scan"),
                  _step("coding", "List what it depends on", action="dependencies"),
                  _step("coding", "See what has changed", action="git_status"),
                  _step("write", "Say what needs attention first", instruction=(
                      "Give a short health report, most serious first:\n{{s1}}\n{{s2}}\n{{s3}}"))],
    },
    "software testing": {
        "description": "Find code without tests, run the tests twice after you allow it, and report",
        "steps": [_step("coding", "Find code no test names", action="test_gaps"),
                  _step("coding", "Run the tests twice to catch unreliable ones", action="test_check"),
                  _step("write", "Write the test report", instruction=(
                      "Report what passed, failed or was unreliable, and what to test next:\n{{s1}}\n{{s2}}"))],
    },
    "development release checklist": {
        "description": "Uncommitted work, tests and problems in the current project, as a release checklist",
        "steps": [_step("coding", "See what is not committed", action="git_status"),
                  _step("coding", "Run the tests, after you allow it", action="test"),
                  _step("coding", "Look for visible mistakes", action="scan"),
                  _step("write", "Write the checklist", needs=["s1", "s3"], instruction=(
                      "Write a release checklist, marking each item done only where these show it. If the tests did "
                      "not run or failed, say so:\n{{s1}}\n{{s2}}\n{{s3}}"))],
    },
    "technology comparison": {
        "description": "Research a technology and write a comparison report; asks what to compare",
        "steps": [_step("research", "Research {topic}", action="start",
                        question="Compare {topic}: what it is, the main alternatives, strengths and limits")],
    },
}
