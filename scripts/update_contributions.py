#!/usr/bin/env python3
"""Generate light and dark GitHub contribution heatmap SVGs via GraphQL."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

REPO_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = REPO_ROOT / "assets"

QUERY = """
query($login: String!) {
  user(login: $login) {
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
            weekday
          }
        }
      }
    }
  }
}
"""

THEMES = {
    "dark": {
        "bg": "#0D1117",
        "border": "#30363D",
        "title": "#F0F6FC",
        "muted": "#8B949E",
        "levels": ["#161B22", "#0E4429", "#006D32", "#26A641", "#39D353"],
    },
    "light": {
        "bg": "#FFFFFF",
        "border": "#D0D7DE",
        "title": "#1F2328",
        "muted": "#57606A",
        "levels": ["#EBEDF0", "#9BE9A8", "#40C463", "#30A14E", "#216E39"],
    },
}

MONTH_NAMES = [
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
]


def get_token() -> str:
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        return token
    return subprocess.check_output(["gh", "auth", "token"], text=True).strip()


def fetch_calendar(login: str, token: str) -> dict:
    payload = json.dumps({"query": QUERY, "variables": {"login": login}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "User-Agent": "rajkksns-heatmap-generator",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub GraphQL HTTP {err.code}: {detail}") from err

    if data.get("errors"):
        raise RuntimeError(f"GitHub GraphQL errors: {data['errors']}")

    user = (data.get("data") or {}).get("user")
    if not user:
        raise RuntimeError(f"GitHub user {login!r} not found")
    return user["contributionsCollection"]["contributionCalendar"]


def format_short_date(iso_date: str) -> str:
    dt = datetime.strptime(iso_date, "%Y-%m-%d")
    return f"{MONTH_NAMES[dt.month - 1]} {dt.day}"


def compute_level(count: int, max_count: int, q1: int, q2: int, q3: int) -> int:
    if count <= 0:
        return 0
    if max_count <= 4:
        return min(4, count)
    if count >= max_count:
        return 4
    if q1 < q3:
        if count <= q1:
            return 1
        if count <= q2:
            return 2
        if count <= q3:
            return 3
        return 4
    ratio = count / max_count
    if ratio <= 0.25:
        return 1
    if ratio <= 0.50:
        return 2
    if ratio <= 0.75:
        return 3
    return 4


def render_heatmap_svg(calendar: dict, palette: dict, login: str) -> str:
    weeks = calendar["weeks"][-53:]
    total = calendar["totalContributions"]

    all_days = [d for w in weeks for d in w["contributionDays"]]
    peak_day = max(all_days, key=lambda d: (d["contributionCount"], d["date"]), default=None)
    peak_count = peak_day["contributionCount"] if peak_day else 0
    peak_date = format_short_date(peak_day["date"]) if peak_day else "N/A"
    now = datetime.now(timezone.utc)
    updated_str = f"{MONTH_NAMES[now.month - 1]} {now.day}, {now.year}"

    non_zero = sorted(d["contributionCount"] for d in all_days if d["contributionCount"] > 0)
    if non_zero:
        n = len(non_zero)
        q1 = non_zero[int(0.25 * (n - 1))]
        q2 = non_zero[int(0.50 * (n - 1))]
        q3 = non_zero[int(0.75 * (n - 1))]
        max_count = non_zero[-1]
    else:
        q1 = q2 = q3 = max_count = 0

    grid_x = 66
    grid_y = 68
    pitch = 15
    cell = 12

    month_labels = []
    last_month = None
    last_label_x = -999
    for col, week in enumerate(weeks):
        days = week["contributionDays"]
        if not days:
            continue
        first_dt = datetime.strptime(days[0]["date"], "%Y-%m-%d")
        month = first_dt.month
        x = grid_x + col * pitch
        if col == 0 and first_dt.day > 20:
            last_month = month
            continue
        if month != last_month:
            if x - last_label_x >= 32:
                month_labels.append(
                    f'  <text x="{x}" y="58" class="sans" font-size="11" fill="{palette["muted"]}">{MONTH_NAMES[month - 1]}</text>'
                )
                last_label_x = x
            last_month = month

    weekday_labels = []
    for row, label in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
        y = grid_y + row * pitch + 10
        weekday_labels.append(
            f'  <text x="28" y="{y}" class="sans" font-size="11" fill="{palette["muted"]}">{label}</text>'
        )

    rects = []
    for col, week in enumerate(weeks):
        x = grid_x + col * pitch
        for day in week["contributionDays"]:
            row = day["weekday"]
            y = grid_y + row * pitch
            count = day["contributionCount"]
            lvl = compute_level(count, max_count, q1, q2, q3)
            fill = palette["levels"][lvl]
            rects.append(
                f'  <rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2.5" fill="{fill}">'
                f'<title>{day["date"]}: {count} contributions</title></rect>'
            )

    legend_rects = []
    for idx, fill in enumerate(palette["levels"]):
        lx = 762 + idx * 15
        legend_rects.append(
            f'  <rect x="{lx}" y="176" width="11" height="11" rx="2" fill="{fill}"/>'
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 896 204" width="100%" role="img" aria-label="GitHub contribution heatmap for @{login}">
  <style>
    .sans {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; }}
  </style>
  <rect x="1" y="1" width="894" height="202" rx="8" fill="{palette['bg']}" stroke="{palette['border']}" stroke-width="1"/>
  <text x="28" y="34" class="sans" font-size="15" font-weight="600" fill="{palette['title']}">{total:,} contributions in the last year</text>
  <text x="868" y="34" text-anchor="end" class="sans" font-size="12" fill="{palette['muted']}">Peak: {peak_count:,} on {peak_date} · Updated {updated_str}</text>
{chr(10).join(month_labels)}
{chr(10).join(weekday_labels)}
{chr(10).join(rects)}
  <text x="28" y="186" class="sans" font-size="11" fill="{palette['muted']}">Rebuilt daily via GitHub GraphQL Action (scripts/update_contributions.py)</text>
  <text x="755" y="186" text-anchor="end" class="sans" font-size="11" fill="{palette['muted']}">Less</text>
{chr(10).join(legend_rects)}
  <text x="868" y="186" text-anchor="end" class="sans" font-size="11" fill="{palette['muted']}">More</text>
</svg>
"""


def main() -> int:
    login = os.environ.get("GITHUB_USER", "rajkksns").strip() or "rajkksns"
    token = get_token()
    if not token:
        print("ERROR: missing GITHUB_TOKEN", file=sys.stderr)
        return 1

    calendar = fetch_calendar(login, token)
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    for theme, palette in THEMES.items():
        out_path = ASSETS_DIR / f"contributions-{theme}.svg"
        svg = render_heatmap_svg(calendar, palette, login)
        out_path.write_text(svg, encoding="utf-8", newline="\n")
        ET.parse(out_path)
        print(f"WROTE {out_path} ({out_path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
