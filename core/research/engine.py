"""Search, read several sources, and report only what they can be shown to say.

A statement is "corroborated" when quotes found word for word in pages from two different
sites support it, "single source" when from one, and unverified when no quote checks out.
That shows the sources say it, not that it is true. Site quality is a rough guide from the
address and the page, and is shown with its reasons.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime
from urllib.parse import urlsplit

from core import llm_task, untrusted
from core.jobs import JobError
from core.knowledge.text import Index, quoted_in, similarity
from core.providers.base import ProviderError
from core.research import history
from core.research.fetch import FetchError, Page, fetch

MAX_SOURCES = 8
PASSAGE = 900
PER_SOURCE = 3
_USER_WRITTEN = ("reddit.com", "quora.com", "medium.com", "blogspot.", "wordpress.com", "stackexchange.com",
                 "stackoverflow.com", "youtube.com", "facebook.com", "x.com", "twitter.com", "tiktok.com",
                 "pinterest.")
_REFERENCE = ("wikipedia.org", "britannica.com", "nature.com", "arxiv.org", "acm.org", "ieee.org", "who.int",
              "europa.eu", "docs.python.org", "developer.mozilla.org", "learn.microsoft.com", "github.com")


@dataclass
class Source:
    number: int
    page: Page
    quality: str = "medium"
    reasons: list = field(default_factory=list)

    @property
    def site(self) -> str:
        return site_of(self.page.url)


def site_of(url: str) -> str:
    """The part of the host that says whose site it is, so two pages of one site count once."""
    host = (urlsplit(url).hostname or "").lower().removeprefix("www.")
    parts = host.split(".")
    if len(parts) > 2:
        keep = 3 if parts[-2] in ("co", "com", "ac", "gov", "org", "net", "edu") and len(parts[-1]) == 2 else 2
        return ".".join(parts[-keep:])
    return host


def credibility(page: Page, today: date | None = None) -> tuple:
    """("higher" | "medium" | "lower", reasons)."""
    host = (urlsplit(page.url).hostname or "").lower()
    score, reasons = 0, []
    labels = host.split(".")
    if "gov" in labels or "edu" in labels or "ac" in labels[:-1] or host.endswith(".int"):
        score, reasons = score + 2, reasons + ["government, university or international body"]
    elif any(host == d or host.endswith("." + d) for d in _REFERENCE):
        score, reasons = score + 1, reasons + ["established reference or primary publisher"]
    if any(d in host for d in _USER_WRITTEN):
        score, reasons = score - 2, reasons + ["anyone can post there"]
    if not page.url.startswith("https://"):
        score, reasons = score - 1, reasons + ["not an encrypted address"]
    if page.published:
        try:
            age = ((today or date.today()) - datetime.strptime(page.published, "%Y-%m-%d").date()).days
        except ValueError:
            age = None
        if age is not None and age > 3 * 365:
            score, reasons = score - 1, reasons + [f"dated {page.published}, which is old"]
        elif age is not None:
            reasons.append(f"dated {page.published}")
    else:
        reasons.append("no publication date")
    if len(page.text) < 800:
        score, reasons = score - 1, reasons + ["very little text"]
    return ("higher" if score >= 1 else "lower" if score <= -2 else "medium"), reasons


def _search(query: str) -> list:
    from actions.web_search import _ddg_search
    return _ddg_search(query, max_results=8)


def _queries(question: str, cancelled) -> list:
    try:
        reply, _ = llm_task.ask_json(
            f"Question: {question}\n\nGive up to 3 short web search queries that would find independent sources "
            'for it, as {"queries": ["..."]}.', cancelled=cancelled)
        queries = [" ".join(str(q).split())[:150] for q in reply.get("queries", [])][:3]
    except (ProviderError, AttributeError, TypeError) as error:
        if isinstance(error, ProviderError) and error.kind == "setup":
            raise
        queries = []
    return list(dict.fromkeys([q for q in queries if q] + [question[:150]]))[:4]


def gather(question: str, job=None) -> tuple:
    """(sources, notes on what could not be read)."""
    say = job.progress if job else lambda text: None
    cancelled = job.cancelled if job else lambda: False
    found: dict = {}
    per_query = []
    for query in _queries(question, cancelled):
        say(f"Searching: {query}")
        per_query.append(_search(query))
    for rank in range(8):  # the best of every search before the rest of any
        for results in per_query:
            if rank < len(results) and results[rank].get("url"):
                found.setdefault(results[rank]["url"].split("#")[0], results[rank])
    if not found:
        raise JobError("The web search returned nothing. Check the network and try again.", "no_results")

    urls, sites = [], {}
    for url in found:  # at most two pages of one site, so one voice does not fill the report
        if sites.get(site_of(url), 0) < 2:
            sites[site_of(url)] = sites.get(site_of(url), 0) + 1
            urls.append(url)
    urls = urls[:MAX_SOURCES + 4]
    say(f"Reading {len(urls)} pages")

    def read(url):
        try:
            return fetch(url), ""
        except FetchError as error:
            return None, f"{url}: {error}"

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(read, urls))
    if job:
        job.check()

    sources, notes = [], []
    for page, problem in results:
        if page is None:
            notes.append(problem)
            continue
        if len(page.text) < 200:
            notes.append(f"{page.url}: hardly any readable text")
            continue
        copy = next((s for s in sources if similarity(s.page.text, page.text) > 0.7), None)
        if copy:
            notes.append(f"{page.url}: a copy of source {copy.number}, counted once")
            continue
        if len(sources) < MAX_SOURCES:
            quality, reasons = credibility(page)
            sources.append(Source(len(sources) + 1, page, quality, reasons))
    if not sources:
        raise JobError("None of the pages found could be read.", "no_sources")
    return sources, notes


def _passages(source: Source, question: str) -> str:
    text = source.page.text
    pieces = [text[i:i + PASSAGE] for i in range(0, min(len(text), 60_000), PASSAGE)]
    best = [i for i, _ in Index(pieces).search(question, PER_SOURCE)]
    return "\n…\n".join(pieces[i] for i in sorted({0, *best}))


def analyse(question: str, sources: list, cancelled=lambda: False) -> dict:
    material = "\n\n".join(untrusted.wrap(f"Source {s.number}: {s.page.title} ({s.site})\n"
                                          f"{_passages(s, question)}", "a web page") for s in sources)
    reply, by = llm_task.ask_json(
        f"{material}\n\nQuestion: {question}\n\nWrite a research result from these sources only. Return "
        '{"summary": "3 to 6 sentences", '
        '"findings": [{"claim": "one statement", "support": [{"source": 1, "quote": "words copied exactly"}]}], '
        '"comparison": [["column", "column"], ["cell", "cell"]], '
        '"disagreements": [{"point": "what they differ on", "positions": [{"source": 1, "quote": "exact words"}]}], '
        '"assumptions": ["what you assumed or inferred"], "open_questions": ["what the sources do not settle"]}. '
        "Use comparison only when the question compares things; otherwise make it an empty list. Every finding "
        "needs a quote of at least six words from each source that supports it. Say when sources disagree.",
        cancelled=cancelled)
    if not isinstance(reply, dict):
        raise ProviderError("The model did not answer in the expected form.")
    reply["by"] = by
    return reply


def check(reply: dict, sources: list) -> list:
    """Each finding with the quotes that really are in their source, and what that amounts to."""
    by_number = {s.number: s for s in sources}
    findings = []
    for item in (reply.get("findings") or [])[:25]:
        if not isinstance(item, dict) or not str(item.get("claim") or "").strip():
            continue
        quotes = []
        for support in item.get("support") or []:
            try:
                source = by_number[int(support["source"])]
                quote = " ".join(str(support["quote"]).split())
            except (KeyError, TypeError, ValueError):
                continue
            if quoted_in(quote, source.page.text, at_least=5):
                quotes.append((source.number, quote))
        sites = {by_number[number].site for number, _ in quotes}
        status = "corroborated" if len(sites) >= 2 else "single source" if quotes else "unverified"
        findings.append({"claim": " ".join(str(item["claim"]).split()), "quotes": quotes, "status": status})
    return findings


def check_disagreements(reply: dict, sources: list) -> list:
    """Points where the model says sources differ, kept only when two sites really say the quoted words."""
    by_number = {s.number: s for s in sources}
    out = []
    for item in (reply.get("disagreements") or [])[:10]:
        positions = []
        for said in (item.get("positions") or [] if isinstance(item, dict) else []):
            try:
                source = by_number[int(said["source"])]
                quote = " ".join(str(said["quote"]).split())
            except (KeyError, TypeError, ValueError):
                continue
            if quoted_in(quote, source.page.text, at_least=5):
                positions.append((source.number, quote))
        if len({by_number[n].site for n, _ in positions}) >= 2 and str(item.get("point") or "").strip():
            out.append({"point": " ".join(str(item["point"]).split()), "positions": positions})
    return out


def _line(text) -> str:
    return " ".join(str(text).split())


def report(question: str, reply: dict, findings: list, sources: list, notes: list) -> str:
    out = [f"# Research: {_line(question)}",
           f"{datetime.now():%d %B %Y, %H:%M} — analysed by {reply.get('by', 'the AI')} from "
           f"{len(sources)} sources.", "## Summary", _line(reply.get("summary") or "No summary.")]

    def section(title, kind, explain):
        chosen = [f for f in findings if f["status"] == kind]
        if not chosen:
            return
        out.extend([f"## {title}", explain])
        for finding in chosen:
            cites = "".join(f"[{n}]" for n in dict.fromkeys(n for n, _ in finding["quotes"]))
            out.append(f"- {finding['claim']} {cites}".rstrip())
            out.extend(f"    - “{quote}” [{n}]" for n, quote in finding["quotes"])

    section("Verified facts", "corroborated", "Quotes found in pages from at least two different sites.")
    section("Uncertain: one source only", "single source", "Only one site was found saying this.")
    section("Uncertain: not confirmed", "unverified",
            "No quote for these could be found in the sources. Treat them as the model's own words.")

    differences = check_disagreements(reply, sources)
    if differences:
        out.extend(["## Sources disagree", "Each side is quoted; which is right is not settled here."])
        for item in differences:
            out.append(f"- {item['point']}")
            out.extend(f"    - “{quote}” [{n}]" for n, quote in item["positions"])

    table = [[_line(c).replace("|", "/") for c in row] for row in reply.get("comparison") or []
             if isinstance(row, list) and row]
    if len(table) > 1:
        width = len(table[0])
        rows = [(row + [""] * width)[:width] for row in table]
        out.extend(["## Comparison", "Put together by the model; check it against the facts above.",
                    "\n".join(["| " + " | ".join(rows[0]) + " |", "|" + " --- |" * width]
                              + ["| " + " | ".join(r) + " |" for r in rows[1:]])])
    for key, title in (("assumptions", "Assumptions and inferences"), ("open_questions", "Still open")):
        items = [_line(i) for i in reply.get(key) or [] if str(i).strip()]
        if items:
            out.extend([f"## {title}", "\n".join(f"- {i}" for i in items)])
    out.append("## Sources")
    out.append("\n".join(f"{s.number}. {_line(s.page.title) or s.site} — <{s.page.url}>  \n"
                         f"    Quality guess: {s.quality} ({', '.join(s.reasons) or 'nothing notable'})"
                         for s in sources))
    if notes:
        out.extend(["## Not used", "\n".join(f"- {n}" for n in notes[:12])])
    return "\n\n".join(out) + "\n"


def research(question: str, job=None) -> dict:
    """The whole run. Returns the saved history entry, with the report in it."""
    question = " ".join(str(question or "").split())
    if not question:
        raise JobError("Say what to research.", "no_question")
    cancelled = job.cancelled if job else lambda: False
    sources, notes = gather(question, job)
    if job:
        job.progress(f"Comparing {len(sources)} sources")
    reply = analyse(question, sources, cancelled)
    findings = check(reply, sources)
    text = report(question, reply, findings, sources, notes)
    entry = history.add(question, _line(reply.get("summary", "")), text, len(sources))
    if job:
        counts = {kind: sum(f["status"] == kind for f in findings)
                  for kind in ("corroborated", "single source", "unverified")}
        job.data.update(research=entry["id"], report=text, counts=counts)
    return entry
