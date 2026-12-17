#!/usr/bin/env python3
"""Generate a local live-activity SVG for the GitHub profile README.

Uses public GitHub GraphQL data and writes assets/activity.svg. The README then
shows a stable local asset while GitHub Actions keeps it fresh.

The layout mirrors the "activity" frame of the README graphics Figma file: a
sheet that is half white and half black, like the paper used to take a spore
print. The print in the middle has one ray per day; a table of figures sits on
the white half and the repositories with the most commits on the black half.
"""

from __future__ import annotations

import json
import math
import os
import urllib.request
from datetime import date, datetime
from pathlib import Path
from xml.sax.saxutils import escape

USERNAME = os.environ.get("PROFILE_USERNAME", "Micoh18")
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "activity.svg"

# Palette shared with the banner, divider and project covers.
WHITE = "#F3F0E8"   # light half of the sheet
BLACK = "#131211"   # dark half of the sheet
INK = "#1D1A17"     # text on the light half
GREY = "#6B655C"    # secondary text on the light half
CREAM = "#DDD6C6"   # text on the dark half
OCHRE = "#C0772B"   # the only data colour; it reads on both halves

# An SVG shown through <img> cannot load web fonts, so these stand in for the
# Cormorant Garamond / Courier Prime used in the Figma file.
SERIF = "Georgia, 'Times New Roman', serif"
MONO = "'Courier New', Courier, monospace"

WIDTH, HEIGHT = 1200, 432
SEAM = WIDTH // 2
DAYS_SHOWN = 182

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


def text(x: float, y: float, content: str, *, family: str = MONO, size: float = 15, weight: int = 400,
         fill: str = INK, anchor: str = "start", italic: bool = False) -> str:
    extra = ' font-style="italic"' if italic else ""
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="{family}" font-size="{size}" font-weight="{weight}" '
            f'fill="{fill}" text-anchor="{anchor}"{extra}>{escape(content)}</text>')


def heading(x: float, y: float, content: str, fill: str) -> str:
    return text(x, y, content, family=SERIF, size=38, weight=700, fill=fill, italic=True)


def ray_cap(counts: list[int]) -> int:
    """Length scale for the rays: the 95th percentile of active days, so one huge day does not flatten the rest."""
    active = sorted(c for c in counts if c > 0)
    if not active:
        return 1
    return max(4, active[min(len(active) - 1, int(len(active) * 0.95))])


def render_print(days: list[dict], cx: float, cy: float, cap: int) -> str:
    """One ray per day, oldest first, clockwise from the top. Empty days leave a dot on the inner ring."""
    inner, reach, label_r = 34, 112, 182
    n = max(len(days), 1)
    parts = []
    for i, day in enumerate(days):
        count = int(day["contributionCount"] or 0)
        angle = -math.pi / 2 + i * 2 * math.pi / n
        co, si = math.cos(angle), math.sin(angle)
        tip = f'<title>{escape(day["date"])}: {count}</title>'
        if count <= 0:
            parts.append(f'<circle cx="{cx + inner * co:.1f}" cy="{cy + inner * si:.1f}" r="1" fill="{OCHRE}" fill-opacity="0.6">{tip}</circle>')
            continue
        outer = inner + 6 + reach * min(count, cap) / cap
        parts.append(
            f'<path d="M{cx + inner * co:.1f} {cy + inner * si:.1f}L{cx + outer * co:.1f} {cy + outer * si:.1f}" '
            f'stroke="{OCHRE}" stroke-width="2.6" stroke-linecap="round">{tip}</path>'
        )
        if count > cap:
            parts.append(f'<circle cx="{cx + (outer + 7) * co:.1f}" cy="{cy + (outer + 7) * si:.1f}" r="2.4" fill="{OCHRE}"/>')
        # A tick and a label where each month begins. Labels take the ink of the half they land on.
    for i, day in enumerate(days):
        if day["date"][8:10] != "01":
            continue
        angle = -math.pi / 2 + i * 2 * math.pi / n
        co, si = math.cos(angle), math.sin(angle)
        x, y = cx + label_r * co, cy + label_r * si
        fill = INK if x < SEAM else CREAM
        anchor = "middle"
        if abs(x - SEAM) < 18:  # keep a label from straddling the seam
            anchor, x = ("end", SEAM - 6) if x < SEAM else ("start", SEAM + 6)
        parts.append(f'<path d="M{cx + 160 * co:.1f} {cy + 160 * si:.1f}L{cx + 168 * co:.1f} {cy + 168 * si:.1f}" stroke="{fill}"/>')
        parts.append(text(x, y + 4, datetime.fromisoformat(day["date"]).strftime("%b").lower(), size=12.5, fill=fill, anchor=anchor))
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
        return text(x, y + 20, "Not enough public data yet.", fill=CREAM)
    max_count = max(item["count"] for item in top_repos) or 1
    parts = []
    for i, item in enumerate(top_repos[:5]):
        yy = y + i * 50
        bar = max(6, round(width * item["count"] / max_count))
        parts.append(text(x, yy + 12, item["name"][:26], weight=700, fill=CREAM))
        parts.append(text(x + width, yy + 12, str(item["count"]), weight=700, fill=CREAM, anchor="end"))
        parts.append(f'<rect x="{x}" y="{yy + 24}" width="{bar}" height="4" fill="{OCHRE}"/>')
    return "\n  ".join(parts)


def render_svg(user: dict) -> str:
    cc = user["contributionsCollection"]
    days = [day for week in cc["contributionCalendar"]["weeks"] for day in week["contributionDays"]]
    recent_30 = sum(int(d["contributionCount"] or 0) for d in days[-30:])
    recent_7 = sum(int(d["contributionCount"] or 0) for d in days[-7:])
    current_streak, best_streak, busiest = streak_stats(days)
    shown = days[-DAYS_SHOWN:]
    cap = ray_cap([int(d["contributionCount"] or 0) for d in shown])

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
        latest = f'latest: {pushed[0]["name"][:16]}, {short_date(pushed[0]["pushedAt"])}'
    else:
        latest = f'updated {date.today().strftime("%-d %b")}'

    left, left_end, right, right_end = 48, 384, 816, 1152
    rows = [
        ("contributions, 12 mo", f'{cc["contributionCalendar"]["totalContributions"]:,}'),
        ("commits, 12 mo", f'{cc["totalCommitContributions"]:,}'),
        ("last 30 days", f"{recent_30:,}"),
        ("last 7 days", f"{recent_7:,}"),
        ("streak, now / best", f"{current_streak}d / {best_streak}d"),
        ("busiest day", str(busiest)),
    ]
    table = "\n  ".join(
        text(left, 124 + i * 27, key, fill=GREY) + text(left_end, 124 + i * 27, value, weight=700, anchor="end")
        for i, (key, value) in enumerate(rows)
    )
    legend = [
        f"Print: one ray per day, last {DAYS_SHOWN // 7} weeks,",
        "clockwise from the top. Longer = more;",
        f"a dot marks a day past {cap}.",
    ]
    legend_svg = "\n  ".join(text(left, 352 + i * 18, line, size=12.5, fill=GREY) for i, line in enumerate(legend))

    return f'''<svg width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}" fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-labelledby="title desc">
  <title id="title">Live activity for {escape(USERNAME)}</title>
  <desc id="desc">A table of contribution figures for the last twelve months, a radial chart with one ray per day for the last {DAYS_SHOWN // 7} weeks, and the public repositories with the most commits.</desc>

  <rect width="{SEAM}" height="{HEIGHT}" fill="{WHITE}"/>
  <rect x="{SEAM}" width="{WIDTH - SEAM}" height="{HEIGHT}" fill="{BLACK}"/>
  <path d="M{left} 96H{left_end}" stroke="{INK}" stroke-width="0.75"/>
  <path d="M{right} 96H{right_end}" stroke="{CREAM}" stroke-opacity="0.5" stroke-width="0.75"/>

  {heading(left - 2, 74, "Activity", INK)}
  {table}
  {legend_svg}

  {render_print(shown, SEAM, HEIGHT / 2, cap)}

  {heading(right - 2, 74, "Most commits", CREAM)}
  {render_bars(top_repos, right, 116, right_end - right)}
  {text(right, 396, "last 12 months", size=12.5, fill=CREAM)}
  {text(right_end, 396, latest, size=12.5, fill=CREAM, anchor="end")}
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
