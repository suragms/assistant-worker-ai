"""A job description beside what the user has confirmed about themself. It claims nothing for them."""
from __future__ import annotations

import re

from core.coding.repo import CodeError, Repo
from core.knowledge import project_intel, projects
from memory import memory_manager

_TERMS = """Python, Java, JavaScript, TypeScript, C++, C#, .NET, Go, Rust, PHP, Ruby, Kotlin, Swift, Dart, SQL,
HTML, CSS, React, Angular, Vue, Next.js, Node.js, Express, Django, Flask, FastAPI, Spring, Rails, Flutter, PyQt6,
PostgreSQL, MySQL, MongoDB, Redis, SQLite, Docker, Kubernetes, AWS, Azure, GCP, Terraform, Ansible, Linux, Git,
CI/CD, REST, GraphQL, gRPC, Kafka, RabbitMQ, Spark, Airflow, pandas, NumPy, PyTorch, TensorFlow,
machine learning, deep learning, LLM, data analysis, Power BI, Tableau, Excel, Figma, Jira, Scrum, Agile,
unit testing, Selenium, microservices, system design"""
TERMS = tuple(term.strip() for term in _TERMS.split(","))
# Also everyday words: these count only when written as the name is.
_WORDS = {"Go", "Express", "Spring", "Rails", "Excel", "Swift", "Dart", "Rust", "REST", "Spark", "Agile"}
MAX_TEXT = 30_000


def _in(term: str, text: str) -> bool:
    flags = 0 if term in _WORDS else re.IGNORECASE
    return re.search(rf"(?<![\w+#.]){re.escape(term)}(?![\w+#]|\.\w)", text, flags) is not None


def confirmed_skills() -> dict:
    """name -> what the user said about it. Guesses are not skills."""
    return {row["key"].replace("_", " "): row["value"] for row in memory_manager.all_entries_for_ui()
            if row["category"] == "skills" and row["source"] != "inferred" and not row["expired"]}


def _seen_in_projects() -> dict:
    found: dict = {}
    for project in projects.all_projects():
        try:
            used = project_intel.technologies(Repo(project.get("folder")))
        except CodeError:
            continue
        for name in used:
            found.setdefault(name.lower(), []).append(project["name"])
    return found


def compare(description: str) -> str:
    text = " ".join(str(description or "").split())[:MAX_TEXT]
    if not text:
        return "Give me the job description, as text or as a file."
    skills = confirmed_skills()
    wanted = [term for term in TERMS if _in(term, text)]
    wanted += [name for name in skills if _in(name, text) and name.lower() not in {w.lower() for w in wanted}]
    if not wanted:
        return "I did not recognise any technical skills in that description, so there is nothing to compare."
    have = {name.lower(): value for name, value in skills.items()}
    seen = _seen_in_projects()
    yours = [f"- {t}: {have[t.lower()]}" for t in wanted if t.lower() in have]
    shown = [f"- {t}: in your project{'s' if len(seen[t.lower()]) > 1 else ''} {', '.join(seen[t.lower()][:3])}"
             for t in wanted if t.lower() not in have and t.lower() in seen]
    missing = [t for t in wanted if t.lower() not in have and t.lower() not in seen]
    parts = [f"Skills the description names: {', '.join(wanted)}.",
             "You have said you have:\n" + ("\n".join(yours) or "- none of them yet")]
    if shown:
        parts.append("Used in your projects, but you have not listed them as skills (confirm before claiming):\n"
                     + "\n".join(shown))
    parts.append("Not in your profile: " + (", ".join(missing) or "none"))
    checklist = ["Read the whole description; only known technology names are compared here, not experience, "
                 "degrees or location.", "Tell me any skill above that is missing from your profile."]
    checklist += [f"Decide how to answer for {t}." for t in missing[:8]]
    parts.append("Before applying:\n" + "\n".join(f"- {line}" for line in checklist))
    return "\n\n".join(parts)
