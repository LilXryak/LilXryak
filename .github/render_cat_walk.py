"""Regenerate Cat Walk using public repository default branches only."""
from base64 import b64decode, b64encode
from collections import Counter
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
import json
import os
import sys
import xml.etree.ElementTree as ET

OWNER = "LilXryak"
PROFILE = "LilXryak/LilXryak"
TARGET = "assets/cat-walk.svg"
TEMPLATE = Path(__file__).with_name("cat-walk-template.svg")
COLORS = ("#2D2340", "#684293", "#8960BD", "#B480EB", "#E8C9FF")


def api(path, params=None, payload=None):
    if not path.startswith("/"):
        raise ValueError("Expected relative API path")
    url = "https://api.github.com" + path
    if params:
        url += "?" + urlencode(params)
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "LilXryak-Cat-Walk"}
    token = os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    data = json.dumps(payload).encode() if payload is not None else None
    if data:
        headers["Content-Type"] = "application/json"
    req = Request(url, data=data, headers=headers, method="PUT" if data else "GET")
    with urlopen(req, timeout=30) as resp:
        return json.load(resp)


def pages(path, **params):
    for page in range(1, 21):
        data = api(path, {**params, "per_page": 100, "page": page})
        if not isinstance(data, list):
            raise ValueError("Unexpected GitHub data")
        yield from data
        if len(data) < 100:
            return
    raise RuntimeError("Too many results; old graph kept")


def collect(start, end):
    repos = [
        r for r in pages(f"/users/{OWNER}/repos", type="owner")
        if r.get("visibility") == "public" and r.get("private") is False
        and (r.get("owner") or {}).get("login", "").casefold() == OWNER.casefold()
    ]
    if not any(r.get("full_name", "").casefold() == PROFILE.casefold() for r in repos):
        raise RuntimeError("Profile repo not found in public list; old graph kept")
    counts, seen = Counter(), set()
    for r in repos:
        if not r.get("default_branch"):
            continue
        name = quote(r["name"], safe="")
        try:
            for c in pages(f"/repos/{OWNER}/{name}/commits", author=OWNER,
                           sha=r["default_branch"], since=f"{start}T00:00:00Z",
                           until=f"{end}T23:59:59Z"):
                sha = c["sha"]
                who = (c.get("author") or {}).get("login", "")
                when = datetime.fromisoformat(c["commit"]["author"]["date"].replace("Z", "+00:00")).date()
                if who.casefold() == OWNER.casefold() and start <= when <= end and sha not in seen:
                    counts[when] += 1
                    seen.add(sha)
        except HTTPError as exc:
            if exc.code != 409:  # GitHub uses 409 for an empty repository.
                raise
    return counts, len(repos)


def render(counts, repo_count, start, end):
    monday = start - timedelta(days=start.weekday())
    cells, months = [], []
    for day_index in range((end - start).days + 1):
        day = start + timedelta(days=day_index)
        week, row = divmod((day - monday).days, 7)
        # 365 days intersect at most 53 columns.
        x, y = 72 + week * 16, 105 + row * 16
        n = counts.get(day, 0)
        level = 0 if n == 0 else 1 if n == 1 else 2 if n <= 3 else 3 if n <= 6 else 4
        label = f"<title>{day}: {n} {'commit' if n == 1 else 'commits'}</title>" if n else ""
        cells.append(f'<rect x="{x}" y="{y}" width="12" height="12" rx="3" fill="{COLORS[level]}">{label}</rect>')
        if day.day == 1:
            months.append(f'<text x="{x}" y="90">{day:%b}</text>')
    n = sum(counts.values())
    summary = f"{n} public {'commit' if n == 1 else 'commits'} · {repo_count} public {'repo' if repo_count == 1 else 'repos'}"
    footer = f"Public default branches · {start:%b %d, %Y} – {end:%b %d, %Y} · UTC"
    svg = TEMPLATE.read_text(encoding="utf-8")
    for marker, value in {"SUMMARY": escape(summary), "FOOTER": escape(footer),
                          "CELLS": ''.join(cells), "MONTHS": ''.join(months)}.items():
        svg = svg.replace(f"__{marker}__", value)
    ET.fromstring(svg)
    return svg.encode("utf-8")


def main():
    end = datetime.now(timezone.utc).date()
    start = end - timedelta(days=364)
    if "--self-test" in sys.argv:
        svg = render({end: 2}, 1, start, end)
        assert b"2 public commits" in svg and svg.count(b'width="12" height="12"') == 370
        print("Cat Walk template, count and 365-day grid checks passed.")
        return
    counts, repo_count = collect(start, end)
    svg = render(counts, repo_count, start, end)
    if "--dry-run" in sys.argv:
        print(f"Validated {sum(counts.values())} commits across {repo_count} public repositories; did not write.")
        return
    path = f"/repos/{PROFILE}/contents/{TARGET}"
    existing = api(path)
    if b64decode(existing["content"]) == svg:
        print("Graph unchanged.")
        return
    result = api(path, payload={"message": "Refresh Cat Walk public activity",
                                "content": b64encode(svg).decode(), "sha": existing["sha"]})
    print("Updated Cat Walk:", result["commit"]["sha"])


if __name__ == "__main__":
    main()
