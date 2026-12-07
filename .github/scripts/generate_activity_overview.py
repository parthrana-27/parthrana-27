#!/usr/bin/env python3
"""Generate GitHub-native light and dark Activity Overview (+) SVG cards."""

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
      commitContributionsByRepository(maxRepositories: 100) {
        repository { nameWithOwner isPrivate stargazerCount }
        contributions { totalCount }
      }
      pullRequestContributionsByRepository(maxRepositories: 100) {
        repository { nameWithOwner isPrivate stargazerCount }
        contributions { totalCount }
      }
      issueContributionsByRepository(maxRepositories: 100) {
        repository { nameWithOwner isPrivate stargazerCount }
        contributions { totalCount }
      }
      pullRequestReviewContributionsByRepository(maxRepositories: 100) {
        repository { nameWithOwner isPrivate stargazerCount }
        contributions { totalCount }
      }
    }
  }
}
"""

# GitHub Primer light & dark Activity Overview palette
THEMES: dict[str, dict[str, str]] = {
    "light": {
        "bg": "#ffffff",
        "border": "#d0d7de",
        "divider": "#d8dee4",
        "text": "#1f2328",
        "muted": "#656d76",
        "link": "#0969da",
        "icon": "#656d76",
        "accent": "#2da44e",
        "fill": "#40c463",
        "dot_fill": "#ffffff",
    },
    "dark": {
        "bg": "#0d1117",
        "border": "#30363d",
        "divider": "#30363d",
        "text": "#e6edf3",
        "muted": "#8b949e",
        "link": "#4493f8",
        "icon": "#8b949e",
        "accent": "#3fb950",
        "fill": "#2ea043",
        "dot_fill": "#ffffff",
    },
}


@dataclass(frozen=True)
class ActivityStats:
    """Contribution counts and contributed repositories for Activity Overview."""

    commits: int
    pull_requests: int
    issues: int
    code_reviews: int
    contributed_repos: tuple[str, ...]
    total_repos: int


def _collect_contributed_repos(cc: dict, username: str) -> tuple[tuple[str, ...], int]:
    """Aggregate public contributed repositories sorted by contribution count and stars."""
    repo_scores: dict[str, list[int]] = {}
    profile_repo = f"{username}/{username}".lower()
    buckets = (
        "commitContributionsByRepository",
        "pullRequestContributionsByRepository",
        "issueContributionsByRepository",
        "pullRequestReviewContributionsByRepository",
    )
    for key in buckets:
        for entry in cc.get(key) or []:
            repo = entry.get("repository") or {}
            name = repo.get("nameWithOwner")
            if not name or repo.get("isPrivate") or name.lower() == profile_repo:
                continue
            count = int((entry.get("contributions") or {}).get("totalCount", 0))
            stars = int(repo.get("stargazerCount", 0))
            if name not in repo_scores:
                repo_scores[name] = [0, stars]
            repo_scores[name][0] += count

    ranked = sorted(
        repo_scores.items(),
        key=lambda item: (item[1][0], item[1][1], item[0].lower()),
        reverse=True,
    )
    top_names = tuple(name for name, _ in ranked[:3])
    return top_names, len(ranked)


def fetch_activity_stats(username: str, token: str) -> ActivityStats:
    """Query GitHub GraphQL API for the user's 12-month Activity Overview data."""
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
    top_repos, total_repos = _collect_contributed_repos(cc, username)

    return ActivityStats(
        commits=commits,
        pull_requests=pull_requests,
        issues=issues,
        code_reviews=code_reviews,
        contributed_repos=top_names_guard(top_repos),
        total_repos=total_repos,
    )


def top_names_guard(names: tuple[str, ...]) -> tuple[str, ...]:
    """Shorten overly long owner/repo strings cleanly so left-column text never clips."""
    trimmed: list[str] = []
    for idx, name in enumerate(names):
        limit = 34 if idx == 0 else 44
        trimmed.append(name if len(name) <= limit else name[: limit - 3] + "...")
    return tuple(trimmed)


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
    """Scale each axis linearly relative to the max category, matching GitHub's + chart."""
    if count <= 0 or max_count <= 0:
        return 0.0
    return max(5.0, max_radius * 0.88 * (count / max_count))


def _render_repo_lines(stats: ActivityStats, t: dict[str, str]) -> str:
    """Render the left-side 'Contributed to ...' block matching GitHub's layout."""
    repos = stats.contributed_repos
    if not repos:
        return (
            f'  <text x="48" y="88" font-size="13" fill="{t["muted"]}">'
            "No public repository contributions in the last year</text>"
        )

    lines: list[str] = []
    others = max(0, stats.total_repos - len(repos))
    for idx, repo in enumerate(repos):
        y = 88 + idx * 22
        suffix = "," if idx < len(repos) - 1 else ""
        prefix = (
            f'<tspan fill="{t["text"]}">Contributed to </tspan>' if idx == 0 else ""
        )
        lines.append(
            f'  <text x="48" y="{y}" font-size="13" fill="{t["link"]}">'
            f"{prefix}{escape(repo)}{suffix}</text>"
        )

    if others > 0:
        y = 88 + len(repos) * 22
        noun = "repository" if others == 1 else "repositories"
        lines.append(
            f'  <text x="48" y="{y}" font-size="13" fill="{t["text"]}">'
            f"and {others} other {noun}</text>"
        )
    return "\n".join(lines)


def render_svg(username: str, stats: ActivityStats, theme_name: str) -> str:
    """Render a themed GitHub Activity Overview SVG with repo list and + cross graph."""
    t = THEMES[theme_name]
    counts = [stats.commits, stats.pull_requests, stats.issues, stats.code_reviews]
    pcts = compute_percentages(counts)
    max_count = max(counts)
    max_radius = 74.0
    cx, cy = 605.0, 130.0

    # GitHub axis order: top=Code review, right=Issues, bottom=Pull requests, left=Commits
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

    # Deduplicate overlapping center dots when multiple axes are 0
    seen_pts: set[tuple[float, float]] = set()
    dots: list[str] = []
    for x, y in points:
        key = (round(x, 1), round(y, 1))
        if key in seen_pts:
            continue
        seen_pts.add(key)
        dots.append(
            f'  <circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="{t["dot_fill"]}" stroke="{t["accent"]}" stroke-width="2" />'
        )
    dots_svg = "\n".join(dots)

    repo_lines_svg = _render_repo_lines(stats, t)
    safe_user = escape(username)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="820" height="260" viewBox="0 0 820 260" role="img" aria-label="Activity overview for @{safe_user}">
  <style>
    text {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; }}
  </style>
  <rect x="0.5" y="0.5" width="819" height="259" rx="6" fill="{t["bg"]}" stroke="{t["border"]}" />

  <text x="24" y="38" font-size="16" font-weight="400" fill="{t["text"]}">Activity overview</text>

  <!-- GitHub repo octicon -->
  <path fill-rule="evenodd" clip-rule="evenodd" transform="translate(24, 75)" fill="{t["icon"]}" d="M2 2.5A2.5 2.5 0 0 1 4.5 0h8.75a.75.75 0 0 1 .75.75v12.5a.75.75 0 0 1-.75.75h-2.5a.75.75 0 0 1 0-1.5h1.75v-2h-8a1 1 0 0 0-.714 1.7.75.75 0 1 1-1.072 1.05A2.495 2.495 0 0 1 2 11.5Zm10.5-1h-8a1 1 0 0 0-1 1v6.708A2.486 2.486 0 0 1 4.5 9h8ZM5 12.25a.25.25 0 0 1 .25-.25h3.5a.25.25 0 0 1 .25.25v3.25a.25.25 0 0 1-.4.2l-1.45-1.087a.249.249 0 0 0-.3 0L5.4 15.7a.25.25 0 0 1-.4-.2Z" />

{repo_lines_svg}

  <line x1="400" y1="20" x2="400" y2="240" stroke="{t["divider"]}" stroke-width="1" />

  <!-- Green + crosshairs matching GitHub Activity overview -->
  <line x1="{cx - max_radius:.1f}" y1="{cy:.1f}" x2="{cx + max_radius:.1f}" y2="{cy:.1f}" stroke="{t["accent"]}" stroke-width="2" stroke-linecap="round" />
  <line x1="{cx:.1f}" y1="{cy - max_radius:.1f}" x2="{cx:.1f}" y2="{cy + max_radius:.1f}" stroke="{t["accent"]}" stroke-width="2" stroke-linecap="round" />

  <polygon points="{polygon_points}" fill="{t["fill"]}" fill-opacity="0.45" stroke="{t["accent"]}" stroke-width="2" stroke-linejoin="round" />
{dots_svg}

  <!-- Top: Code review -->
  <text x="{cx:.1f}" y="27" font-size="12" text-anchor="middle" fill="{t["muted"]}">{pcts[3]}%</text>
  <text x="{cx:.1f}" y="43" font-size="12" text-anchor="middle" fill="{t["muted"]}">Code review</text>

  <!-- Right: Issues -->
  <text x="{cx + max_radius + 44:.1f}" y="{cy - 4:.1f}" font-size="12" text-anchor="middle" fill="{t["muted"]}">{pcts[2]}%</text>
  <text x="{cx + max_radius + 44:.1f}" y="{cy + 12:.1f}" font-size="12" text-anchor="middle" fill="{t["muted"]}">Issues</text>

  <!-- Bottom: Pull requests -->
  <text x="{cx:.1f}" y="226" font-size="12" text-anchor="middle" fill="{t["muted"]}">{pcts[1]}%</text>
  <text x="{cx:.1f}" y="242" font-size="12" text-anchor="middle" fill="{t["muted"]}">Pull requests</text>

  <!-- Left: Commits -->
  <text x="{cx - max_radius - 44:.1f}" y="{cy - 4:.1f}" font-size="12" text-anchor="middle" fill="{t["muted"]}">{pcts[0]}%</text>
  <text x="{cx - max_radius - 44:.1f}" y="{cy + 12:.1f}" font-size="12" text-anchor="middle" fill="{t["muted"]}">Commits</text>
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
    parser.add_argument("--commits", type=int, default=754)
    parser.add_argument("--prs", type=int, default=18)
    parser.add_argument("--issues", type=int, default=0)
    parser.add_argument("--reviews", type=int, default=0)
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
            contributed_repos=(
                "microsoft/terminal",
                "microsoft/vscode-docs",
                "apache/airflow",
            ),
            total_repos=15,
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
