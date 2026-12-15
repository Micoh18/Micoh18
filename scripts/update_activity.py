#!/usr/bin/env python3
"""Generate a local live-activity SVG for the GitHub profile README.

Uses public GitHub GraphQL data and writes assets/activity.svg. The README then
shows a stable local asset while GitHub Actions keeps it fresh.

The layout mirrors the "activity" frame of the README graphics Figma file:
three headline figures and a 26-week heatmap on the left, the repositories
with the most commits on the right.
"""

from __future__ import annotations

import json
import os
import urllib.request
from datetime import date, datetime
from pathlib import Path
from xml.sax.saxutils import escape

USERNAME = os.environ.get("PROFILE_USERNAME", "Micoh18")
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "activity.svg"

# Palette shared with the banner, divider and project covers.
INK = "#0B1116"
CREAM = "#F3EAD7"
MUTED = "#8E9A96"
GREEN = "#7DD3A8"
AMBER = "#F4B860"
VIOLET = "#C084FC"
TRACK = "#17211D"
# Sequential ramp for the heatmap: one hue, darker = fewer, lighter = more.
HEAT = [TRACK, "#1E4D38", "#2C7A56", "#4FB083", "#A6EBC9"]

SERIF = "ui-serif, Georgia, 'Times New Roman', serif"
MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"

WIDTH, HEIGHT = 1200, 432
WEEKS_SHOWN = 26

QUERY = """
query($login:String!){
  user(login:$login){
    contributionsCollection {
      totalCommitContributions
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount weekday } }
      }
      commitContributionsByRepository(maxRepositories:20){
        repository { name isPrivate }
        contributions { totalCount }
      }
    }
    repositoriesContributedTo(first:1, contributionTypes:[COMMIT, PULL_REQUEST, REPOSITORY, ISSUE], includeUserRepositories:true){ totalCount }
    repositories(first:8, privacy:PUBLIC, orderBy:{field:PUSHED_AT,direction:DESC}){
      nodes { name pushedAt isFork }
    }
  }
}
"""


def gh_graphql() -> dict:
    headers = {
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
        "User-Agent": f"{USERNAME}-profile-readme-activity",
    }
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = json.dumps({"query": QUERY, "variables": {"login": USERNAME}}).encode()
    req = urllib.request.Request("https://api.github.com/graphql", data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=30) as res:
        payload = json.loads(res.read().decode())
    if payload.get("errors"):
        raise RuntimeError(payload["errors"])
    return payload["data"]["user"]


def short_date(value: str) -> str:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).strftime("%-d %b")
    except Exception:
        return value[:10]


def text(x: float, y: float, content: str, *, family: str = MONO, size: int = 13, weight: int = 500,
         fill: str = MUTED, anchor: str = "start", spacing: float = 0) -> str:
    extra = f' letter-spacing="{spacing}"' if spacing else ""
    return (f'<text x="{x}" y="{y}" font-family="{family}" font-size="{size}" font-weight="{weight}" '
            f'fill="{fill}" text-anchor="{anchor}"{extra}>{escape(content)}</text>')


def eyebrow(x: float, y: float, content: str, fill: str = GREEN, anchor: str = "start") -> str:
    return text(x, y, content.upper(), size=13, weight=600, fill=fill, anchor=anchor, spacing=2.4)


def heat_thresholds(counts: list[int]) -> list[int]:
    """Quartile cut points over active days, so one huge day does not flatten the rest."""
    active = sorted(c for c in counts if c > 0)
    if not active:
        return [1, 2, 3]
    pick = lambda q: active[min(len(active) - 1, int(len(active) * q))]
    return [pick(0.25), pick(0.5), pick(0.75)]


def heat_level(count: int, cuts: list[int]) -> int:
    if count <= 0:
        return 0
    return 1 + sum(1 for cut in cuts if count > cut)


def render_heatmap(weeks: list[list[dict]], x0: int, y0: int) -> str:
    cell, pitch = 15, 18
    shown = weeks[-WEEKS_SHOWN:]
    counts = [int(d["contributionCount"] or 0) for week in shown for d in week]
    cuts = heat_thresholds(counts)
    parts = []
    # One label per month, at the first week that starts in it. A label is dropped
    # when the next one would land less than three columns away.
    starts: list[tuple[int, str]] = []
    for col, week in enumerate(shown):
        first = week[0]["date"]
        if not starts or first[5:7] != starts[-1][1][5:7]:
            starts.append((col, first))
    for i, (col, first) in enumerate(starts):
        next_col = starts[i + 1][0] if i + 1 < len(starts) else len(shown) + 1
        if next_col - col >= 3:
            parts.append(text(x0 + col * pitch, y0 - 10, datetime.fromisoformat(first).strftime("%b").lower(), size=12))
    for col, week in enumerate(shown):
        for day in week:
            count = int(day["contributionCount"] or 0)
            row = int(day["weekday"])
            parts.append(
                f'<rect x="{x0 + col * pitch}" y="{y0 + row * pitch}" width="{cell}" height="{cell}" rx="4" '
                f'fill="{HEAT[heat_level(count, cuts)]}"><title>{escape(day["date"])}: {count}</title></rect>'
            )
    # Legend sits under the grid.
    ly = y0 + 7 * pitch + 12
    parts.append(text(x0, ly + 12, "less", size=12))
    for i, color in enumerate(HEAT):
        parts.append(f'<rect x="{x0 + 40 + i * pitch}" y="{ly}" width="{cell}" height="{cell}" rx="4" fill="{color}"/>')
    parts.append(text(x0 + 40 + len(HEAT) * pitch + 6, ly + 12, "more", size=12))
    return "\n  ".join(parts)


def streak_stats(days: list[dict]) -> tuple[int, int, int]:
    """Current streak, best streak and busiest day. Today may still be empty, so it never breaks a streak."""
    counts = [int(day.get("contributionCount") or 0) for day in days]
    best = run = 0
    for count in counts:
        run = run + 1 if count else 0
        best = max(best, run)
    trailing = counts[:-1] if counts and counts[-1] == 0 else counts
    current = 0
    for count in reversed(trailing):
        if not count:
            break
        current += 1
    return current, best, max(counts, default=0)


def render_bars(top_repos: list[dict], x: int, y: int, width: int) -> str:
    if not top_repos:
        return text(x, y + 20, "Not enough public data yet.", size=15)
    max_count = max(item["count"] for item in top_repos) or 1
    parts = []
    for i, item in enumerate(top_repos[:5]):
        yy = y + i * 46
        bar = max(10, round(width * item["count"] / max_count))
        parts.append(text(x, yy, item["name"][:30], size=15, weight=600, fill=CREAM))
        parts.append(text(x + width, yy, str(item["count"]), size=15, weight=600, fill=AMBER, anchor="end"))
        parts.append(f'<rect x="{x}" y="{yy + 11}" width="{width}" height="8" rx="4" fill="{TRACK}"/>')
        parts.append(f'<rect x="{x}" y="{yy + 11}" width="{bar}" height="8" rx="4" fill="{GREEN}"/>')
    return "\n  ".join(parts)


def render_svg(user: dict) -> str:
    cc = user["contributionsCollection"]
    weeks = [week["contributionDays"] for week in cc["contributionCalendar"]["weeks"]]
    days = [day for week in weeks for day in week]
    recent_30 = sum(int(d["contributionCount"] or 0) for d in days[-30:])
    recent_7 = sum(int(d["contributionCount"] or 0) for d in days[-7:])
    current_streak, best_streak, busiest = streak_stats(days)
    contributed = int((user.get("repositoriesContributedTo") or {}).get("totalCount") or 0)

    # The profile repository only receives the bot's refresh commits, so it is left out.
    own = USERNAME.lower()
    top_repos = [
        {"name": item["repository"]["name"], "count": int(item["contributions"]["totalCount"] or 0)}
        for item in cc["commitContributionsByRepository"]
        if not item["repository"].get("isPrivate") and item["repository"]["name"].lower() != own
    ]
    top_repos.sort(key=lambda r: r["count"], reverse=True)

    pushed = [r for r in user["repositories"]["nodes"] if not r.get("isFork") and r["name"].lower() != own]
    if pushed:
        latest = f'latest · {pushed[0]["name"][:16]} · {short_date(pushed[0]["pushedAt"])}'
    else:
        latest = f'updated · {date.today().strftime("%-d %b")}'

    left, right, right_w = 56, 632, 512
    figures = [
        (left, f'{cc["contributionCalendar"]["totalContributions"]:,}', "contributions · 12 mo"),
        (left + 184, f'{cc["totalCommitContributions"]:,}', "commits · 12 mo"),
        (left + 368, f"{recent_30:,}", "last 30 days"),
    ]
    figure_svg = "\n  ".join(
        text(x, 134, value, family=SERIF, size=54, weight=600, fill=CREAM) + text(x, 162, label)
        for x, value, label in figures
    )
    minis = [
        (right, f"{current_streak}d", "streak now"),
        (right + 128, f"{best_streak}d", "best streak"),
        (right + 256, str(busiest), "busiest day"),
        (right + 384, str(contributed), "repos touched"),
    ]
    mini_svg = "\n  ".join(
        text(x, 378, value, family=SERIF, size=30, weight=600, fill=CREAM) + text(x, 402, label, size=12)
        for x, value, label in minis
    )

    return f'''<svg width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}" fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-labelledby="title desc">
  <title id="title">Live activity for {escape(USERNAME)}</title>
  <desc id="desc">Contributions and commits over the last twelve months, a 26-week contribution heatmap, and the public repositories with the most commits.</desc>
  <defs>
    <linearGradient id="edge" x1="0" y1="0" x2="{WIDTH}" y2="{HEIGHT}" gradientUnits="userSpaceOnUse">
      <stop stop-color="{GREEN}"/><stop offset="0.5" stop-color="{AMBER}"/><stop offset="1" stop-color="{VIOLET}"/>
    </linearGradient>
    <radialGradient id="glow" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(1080 60) scale(520)">
      <stop stop-color="{VIOLET}" stop-opacity="0.14"/><stop offset="1" stop-color="{INK}" stop-opacity="0"/>
    </radialGradient>
  </defs>

  <rect width="{WIDTH}" height="{HEIGHT}" rx="28" fill="{INK}"/>
  <rect width="{WIDTH}" height="{HEIGHT}" rx="28" fill="url(#glow)"/>
  <rect x="0.75" y="0.75" width="{WIDTH - 1.5}" height="{HEIGHT - 1.5}" rx="27.25" stroke="url(#edge)" stroke-opacity="0.4" stroke-width="1.5"/>

  {eyebrow(left, 62, "live activity")}
  {figure_svg}

  {eyebrow(left, 214, f"last {WEEKS_SHOWN} weeks", fill=MUTED)}
  {text(left + 468, 214, f"7 days · {recent_7}", fill=AMBER, weight=600, anchor="end")}
  {render_heatmap(weeks, left, 246)}

  <path d="M594 48V384" stroke="{CREAM}" stroke-opacity="0.1"/>

  {eyebrow(right, 62, "most commits · 12 mo")}
  {text(right + right_w, 62, latest, anchor="end")}
  {render_bars(top_repos, right, 108, right_w)}

  <path d="M{right} 334H{right + right_w}" stroke="{CREAM}" stroke-opacity="0.1"/>
  {mini_svg}
</svg>
'''


def main() -> int:
    user = gh_graphql()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(render_svg(user), encoding="utf-8")
    print(f"Updated {OUT.relative_to(ROOT)} for {USERNAME}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
