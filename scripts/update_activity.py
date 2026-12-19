"""Refresh the profile README using public GitHub activity only."""
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

USER = "roxLiuC"
PROFILE = f"{USER}/{USER}"
START = "<!-- ACTIVITY:START -->"
END = "<!-- ACTIVITY:END -->"
README = Path(__file__).resolve().parents[1] / "README.md"
LOCAL_TZ = timezone(timedelta(hours=8))


def api(path, **params):
    url = f"https://api.github.com/{path}"
    if params:
        url += "?" + urlencode(params)
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{USER}-profile-activity",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token := os.environ.get("GH_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    with urlopen(Request(url, headers=headers), timeout=30) as response:
        return json.load(response)


def search(fetch, qualifier="", sort="created"):
    result = fetch(
        "search/issues",
        q=f"author:{USER} is:public {qualifier}".strip(),
        sort=sort,
        order="desc",
        per_page=30,
    )
    if result.get("incomplete_results"):
        raise RuntimeError("Incomplete GitHub search; preserving the previous timeline.")
    return result["items"]


def collect(fetch=api):
    events = {}

    def add(date, kind, repo, url, number=None):
        if not date or not url or repo.lower() == PROFILE.lower():
            return
        if not url.startswith("https://github.com/"):
            return
        label = f"{repo} #{number}" if number is not None else repo
        events[(kind, url)] = (datetime.fromisoformat(date.replace("Z", "+00:00")),
                               kind, label, url)

    repos = fetch(f"users/{USER}/repos", type="owner", sort="created",
                  direction="desc", per_page=100)
    for repo in repos:
        if repo.get("private", True):
            continue
        kind = "REPO FORKED" if repo.get("fork") else "REPO CREATED"
        add(repo["created_at"], kind, repo["full_name"], repo["html_url"])

    for item in search(fetch):
        if item.get("user", {}).get("login", "").lower() != USER.lower():
            continue
        repo = item["repository_url"].split("/repos/", 1)[1]
        pr = item.get("pull_request")
        kind = "PR OPENED" if pr else "ISSUE OPENED"
        add(item["created_at"], kind, repo, item["html_url"], item["number"])
        if pr and pr.get("merged_at"):
            add(pr["merged_at"], "PR MERGED", repo, item["html_url"], item["number"])

    # A maintainer merging our PR may not appear in our own public event stream.
    for item in search(fetch, "is:pr is:merged", sort="updated"):
        if item.get("user", {}).get("login", "").lower() != USER.lower():
            continue
        repo = item["repository_url"].split("/repos/", 1)[1]
        pr = item.get("pull_request", {})
        add(pr.get("merged_at") or item.get("closed_at"), "PR MERGED",
            repo, item["html_url"], item["number"])

    # Public events can include newly published releases (limited API history).
    for page in range(1, 4):
        batch = fetch(f"users/{USER}/events/public", per_page=100, page=page)
        for event in batch:
            if not event.get("public") or event.get("type") != "ReleaseEvent":
                continue
            payload = event.get("payload", {})
            release = payload.get("release", {})
            if payload.get("action") == "published" and not release.get("draft", False):
                add(event["created_at"], "RELEASE PUBLISHED", event["repo"]["name"],
                    release.get("html_url"))
        if len(batch) < 100:
            break

    return sorted(events.values(), reverse=True)[:25]


def table(rows):
    lines = ["| Date | Event | Repository |", "| :--- | :--- | :--- |"]
    for date, kind, label, url in rows:
        day = date.astimezone(LOCAL_TZ).date().isoformat()
        lines.append(f"| {day} | `{kind}` | [{label}]({url}) |")
    return "\n".join(lines)


def render(rows):
    if not rows:
        return "_No recent public activity._"
    result = table(rows[:5])
    if len(rows) > 5:
        result += ("\n\n<details>\n<summary>More public activity</summary>\n\n"
                   + table(rows[5:]) + "\n\n</details>")
    return result


def replace_activity(readme, rows):
    if readme.count(START) != 1 or readme.count(END) != 1:
        raise ValueError("Expected exactly one pair of README activity markers.")
    before, rest = readme.split(START, 1)
    _, after = rest.split(END, 1)
    return f"{before}{START}\n\n{render(rows)}\n\n{END}{after}"


def main():
    rows = collect()
    # Read all sources successfully before touching the existing README.
    original = README.read_text(encoding="utf-8")
    updated = replace_activity(original, rows)
    if updated != original:
        README.write_text(updated, encoding="utf-8")
    print(f"Rendered {len(rows)} public activities.")


if __name__ == "__main__":
    main()
