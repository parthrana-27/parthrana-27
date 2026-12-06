#!/usr/bin/env python3
"""Generate GitHub-style light and dark Activity Overview (+) SVG cards."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from html import escape
import json
import math
import os
from pathlib import Path
import urllib.error
import urllib.request


GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      totalPullRequestReviewContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
      }
    }
  }
}
"""

THEMES: dict[str, dict[str, str]] = {
    "light": {
        "bg": "#ffffff",
        "border": "#d0d7de",
        "divider": "#d8dee4",
        "text": "#1f2328",
        "muted": "#656d76",
        "track": "#eaeef2",
        "axis": "#8c959f",
        "grid": "#d0d7de",
        "accent": "#2da44e",
        "fill": "#40c463",
    },
    "dark": {
        "bg": "#0d1117",
        "border": "#30363d",
        "divider": "#21262d",
        "text": "#e6edf3",
        "muted": "#8b949e",
        "track": "#21262d",
        "axis": "#6e7681",
        "grid": "#30363d",
        "accent": "#39d353",
        "fill": "#26a641",
    },
}


@dataclass(frozen=True)
class ActivityStats:
    """Contribution counts for the four Activity Overview axes."""

    commits: int
    pull_requests: int
    issues: int
    code_reviews: int
    calendar_total: int

    @property
    def breakdown_total(self) -> int:
        return self.commits + self.pull_requests + self.issues + self.code_reviews


def fetch_activity_stats(username: str, token: str) -> ActivityStats:
    """Query GitHub GraphQL API for the user's 12-month contribution breakdown."""
    payload = json.dumps(
        {"query": GRAPHQL_QUERY, "variables": {"login": username}}
    ).encode("utf-8")
    headers = {
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
        "User-Agent": "activity-overview-svg-generator",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    req = urllib.request.Request(
        "https://api.github.com/graphql", data=payload, headers=headers, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub GraphQL error {exc.code}: {detail}") from exc

    if body.get("errors"):
        raise RuntimeError(f"GitHub GraphQL errors: {body['errors']}")

    user = (body.get("data") or {}).get("user")
    if not user:
        raise RuntimeError(f"GitHub user not found: {username}")

    cc = user["contributionsCollection"]
    commits = int(cc["totalCommitContributions"]) + int(
        cc.get("restrictedContributionsCount", 0)
    )
    pull_requests = int(cc["totalPullRequestContributions"])
    issues = int(cc["totalIssueContributions"])
    code_reviews = int(cc["totalPullRequestReviewContributions"])
    calendar_total = int(cc["contributionCalendar"]["totalContributions"])
    return ActivityStats(
        commits=commits,
        pull_requests=pull_requests,
        issues=issues,
        code_reviews=code_reviews,
        calendar_total=calendar_total,
    )


def compute_percentages(counts: list[int]) -> list[int]:
    """Compute integer percentages using largest remainder so non-empty sums hit 100."""
    total = sum(counts)
    if total <= 0:
        return [0] * len(counts)

    exact = [(c * 100.0) / total for c in counts]
    floors = [int(math.floor(x)) for x in exact]
    remainder = 100 - sum(floors)
    order = sorted(range(len(counts)), key=lambda i: exact[i] - floors[i], reverse=True)
    for idx in order[:remainder]:
        floors[idx] += 1
    return floors


def axis_distance(count: int, max_count: int, max_radius: float) -> float:
    """Scale non-zero axes cleanly so smaller PR/review arms stay visible on the + chart."""
    if count <= 0 or max_count <= 0:
        return 0.0
    ratio = math.sqrt(count / max_count)
    return max(max_radius * 0.18, max_radius * 0.90 * ratio)


def render_svg(username: str, stats: ActivityStats, theme_name: str) -> str:
    """Render a themed Activity Overview SVG with metric rows and a + cross chart."""
    t = THEMES[theme_name]
    metrics = [
        ("Commits", stats.commits),
        ("Pull requests", stats.pull_requests),
        ("Issues", stats.issues),
        ("Code review", stats.code_reviews),
    ]
    pcts = compute_percentages([c for _, c in metrics])
    max_count = max(c for _, c in metrics)
    max_radius = 68.0
    cx, cy = 540.0, 128.0

    # Order around the + cross matching GitHub Activity Overview:
    # top=Code review (idx 3), right=Issues (idx 2), bottom=Pull requests (idx 1), left=Commits (idx 0)
    d_commits = axis_distance(stats.commits, max_count, max_radius)
    d_prs = axis_distance(stats.pull_requests, max_count, max_radius)
    d_issues = axis_distance(stats.issues, max_count, max_radius)
    d_reviews = axis_distance(stats.code_reviews, max_count, max_radius)

    points = [
        (cx, cy - d_reviews),  # top: Code review
        (cx + d_issues, cy),   # right: Issues
        (cx, cy + d_prs),      # bottom: Pull requests
        (cx - d_commits, cy),  # left: Commits
    ]
    polygon_points = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)

    rows_svg: list[str] = []
    for idx, ((label, count), pct) in enumerate(zip(metrics, pcts)):
        y = 92 + idx * 34
        bar_width = max(4.0, 276.0 * (pct / 100.0)) if count > 0 else 0.0
        rows_svg.append(
            f'  <circle cx="33" cy="{y - 4}" r="4" fill="{t["accent"] if count > 0 else t["axis"]}" />\n'
            f'  <text x="45" y="{y}" font-size="13" font-weight="500" fill="{t["text"]}">{escape(label)}</text>\n'
            f'  <text x="321" y="{y}" font-size="13" font-weight="600" text-anchor="end" fill="{t["text"]}">{count:,}'
            f'<tspan font-weight="400" fill="{t["muted"]}"> ({pct}%)</tspan></text>\n'
            f'  <rect x="45" y="{y + 7}" width="276" height="4" rx="2" fill="{t["track"]}" />'
        )
        if bar_width > 0:
            rows_svg.append(
                f'  <rect x="45" y="{y + 7}" width="{bar_width:.1f}" height="4" rx="2" fill="{t["accent"]}" />'
            )

    dots_svg = "\n".join(
        f'  <circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="{t["bg"]}" stroke="{t["accent"]}" stroke-width="2" />'
        for x, y in points
    )

    footer_total = max(stats.calendar_total, stats.breakdown_total)
    safe_user = escape(username)
    rows_joined = "\n".join(rows_svg)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="720" height="250" viewBox="0 0 720 250" role="img" aria-label="Activity Overview for @{safe_user}">
  <style>
    text {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; }}
  </style>
  <rect x="0.5" y="0.5" width="719" height="249" rx="8" fill="{t["bg"]}" stroke="{t["border"]}" />

  <text x="28" y="38" font-size="16" font-weight="600" fill="{t["text"]}">Activity Overview</text>
  <text x="28" y="57" font-size="12" fill="{t["muted"]}">@{safe_user} · Last 12 months</text>

{rows_joined}

  <text x="28" y="231" font-size="11.5" fill="{t["muted"]}">{footer_total:,} total contributions in the last year</text>

  <line x1="358" y1="22" x2="358" y2="228" stroke="{t["divider"]}" stroke-width="1" />

  <!-- Subtle diamond reference at 50% and outer + crosshairs -->
  <polygon points="{cx:.1f},{cy - max_radius * 0.5:.1f} {cx + max_radius * 0.5:.1f},{cy:.1f} {cx:.1f},{cy + max_radius * 0.5:.1f} {cx - max_radius * 0.5:.1f},{cy:.1f}" fill="none" stroke="{t["grid"]}" stroke-width="1" stroke-dasharray="3 3" />
  <line x1="{cx - max_radius:.1f}" y1="{cy:.1f}" x2="{cx + max_radius:.1f}" y2="{cy:.1f}" stroke="{t["axis"]}" stroke-width="1.5" />
  <line x1="{cx:.1f}" y1="{cy - max_radius:.1f}" x2="{cx:.1f}" y2="{cy + max_radius:.1f}" stroke="{t["axis"]}" stroke-width="1.5" />

  <polygon points="{polygon_points}" fill="{t["fill"]}" fill-opacity="0.32" stroke="{t["accent"]}" stroke-width="2" stroke-linejoin="round" />
{dots_svg}

  <!-- Top: Code review -->
  <text x="{cx:.1f}" y="29" font-size="12" font-weight="600" text-anchor="middle" fill="{t["text"]}">{pcts[3]}%</text>
  <text x="{cx:.1f}" y="44" font-size="11.5" text-anchor="middle" fill="{t["muted"]}">Code review</text>

  <!-- Right: Issues -->
  <text x="{cx + max_radius + 12:.1f}" y="{cy - 4:.1f}" font-size="12" font-weight="600" text-anchor="start" fill="{t["text"]}">{pcts[2]}%</text>
  <text x="{cx + max_radius + 12:.1f}" y="{cy + 12:.1f}" font-size="11.5" text-anchor="start" fill="{t["muted"]}">Issues</text>

  <!-- Bottom: Pull requests -->
  <text x="{cx:.1f}" y="216" font-size="12" font-weight="600" text-anchor="middle" fill="{t["text"]}">{pcts[1]}%</text>
  <text x="{cx:.1f}" y="231" font-size="11.5" text-anchor="middle" fill="{t["muted"]}">Pull requests</text>

  <!-- Left: Commits -->
  <text x="{cx - max_radius - 12:.1f}" y="{cy - 4:.1f}" font-size="12" font-weight="600" text-anchor="end" fill="{t["text"]}">{pcts[0]}%</text>
  <text x="{cx - max_radius - 12:.1f}" y="{cy + 12:.1f}" font-size="11.5" text-anchor="end" fill="{t["muted"]}">Commits</text>
</svg>
"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--user",
        default=os.environ.get("GITHUB_REPOSITORY_OWNER", "parthrana-27"),
        help="GitHub username to query",
    )
    parser.add_argument(
        "--out-dir",
        default="dist",
        help="Directory where activity-overview SVGs will be written",
    )
    parser.add_argument("--dry-run", action="store_true", help="Skip API call and use sample counts")
    parser.add_argument("--commits", type=int, default=181)
    parser.add_argument("--prs", type=int, default=17)
    parser.add_argument("--issues", type=int, default=0)
    parser.add_argument("--reviews", type=int, default=4)
    parser.add_argument("--total", type=int, default=1152)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.dry_run:
        stats = ActivityStats(
            commits=args.commits,
            pull_requests=args.prs,
            issues=args.issues,
            code_reviews=args.reviews,
            calendar_total=args.total,
        )
    else:
        token = os.environ.get("GITHUB_TOKEN", "")
        stats = fetch_activity_stats(args.user, token)

    outputs = {
        "light": out_dir / "activity-overview.svg",
        "dark": out_dir / "activity-overview-dark.svg",
    }
    for theme_name, path in outputs.items():
        path.write_text(render_svg(args.user, stats, theme_name), encoding="utf-8")
        print(f"Wrote {path}")


if __name__ == "__main__":
    main()
