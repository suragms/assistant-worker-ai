"""GitHub: repositories, issues, pull requests and recent activity. Nothing is merged or deleted."""
from __future__ import annotations

import re

from core.integrations.base import (Account, IntegrationError, Service, capabilities, line, limit, read, write)

API = "https://api.github.com"
GITHUB = Account(
    id="github", name="GitHub", methods=("token", "device"), hosts=("api.github.com",),
    setup=("Paste a fine-grained personal access token with only the repositories and permissions you want, or "
           "enter the client ID of an OAuth app that has the device flow switched on."),
    token_url="https://github.com/login/oauth/access_token",
    device_url="https://github.com/login/device/code",
    base_scopes=("read:user",),
    headers=(("Accept", "application/vnd.github+json"), ("X-GitHub-Api-Version", "2022-11-28")),
)


def _repo(api, args) -> str:
    """owner/name as given, or the one pushed to last."""
    name = args.get("repo", "")
    if not name:
        found = api.get(f"{API}/user/repos", params={"sort": "pushed", "per_page": 1})
        if not found:
            raise IntegrationError("No repository is visible to this sign-in.", "not_found")
        name = found[0]["full_name"]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+", name) or name.split("/")[1] in (".", ".."):
        raise IntegrationError("Name the repository as owner/name.")
    return name


def _number(args) -> int:
    value = args.get("number", "").lstrip("#")
    if not value.isdigit():
        raise IntegrationError("Give the issue or pull request number.")
    return int(value)


def _item_line(item: dict) -> str:
    where = str(item.get("repository_url", "")).split("/repos/")[-1]
    kind = "PR" if "pull_request" in item or "head" in item else "issue"
    return (f"{where}#{item['number']} {kind}: {line(item.get('title'), 100)} "
            f"(by {item.get('user', {}).get('login', '?')}, updated {str(item.get('updated_at', ''))[:10]})")


def _repos(api, args):
    found = api.get(f"{API}/user/repos", params={"sort": "pushed", "per_page": limit(args)})
    return "\n".join(f"{r['full_name']} (pushed {str(r.get('pushed_at', ''))[:10]}, "
                     f"{r.get('open_issues_count', 0)} open) {line(r.get('description'), 80)}"
                     for r in found) or "No repositories."


def open_issues(api, repo: str = "", count: int = 20) -> list:
    """Open issues of a repository, or everything open that involves the user."""
    if repo:
        found = api.get(f"{API}/repos/{repo}/issues", params={"state": "open", "per_page": count})
        return [{**i, "repository_url": f"{API}/repos/{repo}"} for i in found if "pull_request" not in i]
    return api.get(f"{API}/search/issues", params={"q": "is:open is:issue involves:@me", "per_page": count,
                                                   "sort": "updated"}).get("items", [])


def assigned(api, count: int = 20) -> list:
    return api.get(f"{API}/search/issues", params={"q": "is:open assignee:@me", "per_page": count,
                                                   "sort": "updated"}).get("items", [])


def review_requests(api, count: int = 20) -> list:
    return api.get(f"{API}/search/issues", params={"q": "is:open is:pr review-requested:@me",
                                                   "per_page": count}).get("items", [])


def _issues(api, args):
    repo = _repo(api, args) if args.get("repo") else ""
    return "\n".join(map(_item_line, open_issues(api, repo, limit(args, 20, 50)))) or "No open issues."


def _pulls(api, args):
    repo = _repo(api, args)
    found = api.get(f"{API}/repos/{repo}/pulls", params={"state": "open", "per_page": limit(args)})
    return "\n".join(_item_line({**p, "repository_url": f"{API}/repos/{repo}"})
                     for p in found) or f"No open pull requests in {repo}."


def _activity(api, args):
    repo = _repo(api, args)
    commits = api.get(f"{API}/repos/{repo}/commits", params={"per_page": limit(args)})
    lines = [f"Recent commits in {repo}:"]
    lines += [f"  {c['sha'][:7]} {str(c['commit']['author'].get('date', ''))[:10]} "
              f"{line(c['commit']['message'].splitlines()[0] if c['commit']['message'] else '', 90)}" for c in commits]
    return "\n".join(lines)


def _read(api, args):
    repo, number = _repo(api, args), _number(args)
    item = api.get(f"{API}/repos/{repo}/issues/{number}")
    comments = api.get(f"{API}/repos/{repo}/issues/{number}/comments", params={"per_page": 20})
    parts = [_item_line({**item, "repository_url": f"{API}/repos/{repo}"}), str(item.get("body") or "")[:3000]]
    parts += [f"— {c.get('user', {}).get('login', '?')}: {str(c.get('body') or '')[:800]}" for c in comments]
    return "\n\n".join(parts)[:8000]


def _prepare_issue(api, args):
    repo = _repo(api, args)
    body = args.get("body", "")
    return [f"Open an issue in {repo}", f"Title: {args['title']}", "", body], \
        {"repo": repo, "title": args["title"], "body": body}


def _create_issue(api, args):
    made = api.post(f"{API}/repos/{args['repo']}/issues", json={"title": args["title"], "body": args["body"]})
    return f"Opened {args['repo']}#{made['number']}."


def _prepare_comment(api, args):
    repo, number = _repo(api, args), _number(args)
    item = api.get(f"{API}/repos/{repo}/issues/{number}")
    return [f"Comment on {repo}#{number}: {line(item.get('title'), 100)}", "", args["body"]], \
        {"repo": repo, "number": number, "body": args["body"]}


def _comment(api, args):
    api.post(f"{API}/repos/{args['repo']}/issues/{args['number']}/comments", json={"body": args["body"]})
    return "Commented."


SERVICE = Service(
    id="github", name="GitHub", account=GITHUB,
    read_scopes=("repo",),  # the device flow has no narrower scope for private repositories
    write_scopes=(),
    check=lambda api: api.get(f"{API}/user")["login"],
    capabilities=capabilities(
        read("repositories", "your repositories, most recently pushed first", _repos),
        read("issues", "open issues of a repository, or all that involve you", _issues, "repo"),
        read("pulls", "open pull requests of a repository", _pulls, "repo"),
        read("activity", "recent commits of a repository (default the last pushed)", _activity, "repo"),
        read("read", "an issue or pull request with its comments", _read, "repo number", "number"),
        write("create_issue", "open an issue", _create_issue, _prepare_issue, "repo title body", "repo title"),
        write("comment", "comment on an issue or pull request", _comment, _prepare_comment, "repo number body",
              "repo number body"),
    ),
)
