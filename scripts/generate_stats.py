#!/usr/bin/env python3
"""
Generate dark-mode GitHub telemetry SVG (and fallback contribution grid)
for SwiftByte6 using live public GitHub data and zero external dependencies.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import urllib.request
from pathlib import Path

USERNAME = os.environ.get("GITHUB_USERNAME", "SwiftByte6")
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")
ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"

DARK = {
    "bg": "#0A0E14",
    "bg_grad": "#0F1724",
    "border": "#1E293B",
    "divider": "#162032",
    "text_primary": "#F1F5F9",
    "text_secondary": "#94A3B8",
    "text_muted": "#64748B",
    "accent": "#3B82F6",
    "accent_bright": "#60A5FA",
    "track": "#161E2C",
    "bar_palette": ["#60A5FA", "#3B82F6", "#2563EB", "#4E6A8E", "#334155", "#1E293B"],
    "cal_levels": ["#161B22", "#132A4A", "#1E40AF", "#2563EB", "#60A5FA"],
    "snake": "#93C5FD",
}


def fetch_url(url: str, data: bytes | None = None, extra_headers: dict[str, str] | None = None) -> str:
    headers = {"User-Agent": f"{USERNAME}-profile-telemetry"}
    if GITHUB_TOKEN and "api.github.com" in url:
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read().decode("utf-8")


def fetch_contributions(username: str) -> tuple[int, list[tuple[str, int, int]]]:
    """Parse GitHub's public contributions calendar HTML."""
    page = fetch_url(f"https://github.com/users/{username}/contributions")

    total_match = re.search(r"([\d,]+)\s+contributions\s+in\s+the\s+last\s+year", page)
    year_total = int(total_match.group(1).replace(",", "")) if total_match else 0

    cell_pattern = re.compile(r'data-date="(\d{4}-\d{2}-\d{2})"[^>]*data-level="(\d)"')
    cells_raw = cell_pattern.findall(page)

    id_date_map = dict(
        re.findall(r'id="(contribution-day-component-\d+-\d+)"[^>]*data-date="(\d{4}-\d{2}-\d{2})"', page)
    )
    count_by_date: dict[str, int] = {}
    for cid, count_str in re.findall(
        r'for="(contribution-day-component-\d+-\d+)"[^>]*>(\d+|No)\s+contribution', page
    ):
        if cid in id_date_map:
            count_by_date[id_date_map[cid]] = 0 if count_str == "No" else int(count_str)

    days: list[tuple[str, int, int]] = []
    for date_str, level_str in sorted(set(cells_raw), key=lambda x: x[0]):
        level = int(level_str)
        cnt = count_by_date.get(date_str, level)
        days.append((date_str, level, cnt))

    return year_total, days


def compute_streaks(days: list[tuple[str, int, int]]) -> tuple[int, int, int]:
    """Return (active_days, current_streak, longest_streak) over the calendar window."""
    active_days = sum(1 for _, level, _ in days if level > 0)

    longest = 0
    running = 0
    for _, level, _ in days:
        if level > 0:
            running += 1
            longest = max(longest, running)
        else:
            running = 0

    current = 0
    if days:
        idx = len(days) - 1
        if days[idx][1] == 0:
            idx -= 1
        while idx >= 0 and days[idx][1] > 0:
            current += 1
            idx -= 1

    return active_days, current, longest


def compute_monthly_activity(days: list[tuple[str, int, int]]) -> list[tuple[str, int]]:
    """Aggregate activity across the last 12 calendar months."""
    by_month: dict[str, int] = {}
    for date_str, level, cnt in days:
        ym = date_str[:7]
        by_month[ym] = by_month.get(ym, 0) + (cnt if cnt > 0 else (1 if level > 0 else 0))

    months_sorted = sorted(by_month.items())[-12:]
    return [(dt.datetime.strptime(ym, "%Y-%m").strftime("%b").upper(), val) for ym, val in months_sorted]


def fetch_languages_graphql(username: str) -> tuple[int, dict[str, int]]:
    """Fetch public non-fork repo language bytes in a single GraphQL request."""
    query = """
    query($login: String!) {
      user(login: $login) {
        repositories(first: 100, isFork: false, ownerAffiliations: OWNER, privacy: PUBLIC) {
          totalCount
          nodes {
            languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
              edges {
                size
                node { name }
              }
            }
          }
        }
      }
    }
    """
    payload = json.dumps({"query": query, "variables": {"login": username}}).encode("utf-8")
    resp = json.loads(
        fetch_url(
            "https://api.github.com/graphql",
            data=payload,
            extra_headers={"Content-Type": "application/json"},
        )
    )
    repos_node = resp["data"]["user"]["repositories"]
    lang_bytes: dict[str, int] = {}
    for repo in repos_node["nodes"]:
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            lang_bytes[name] = lang_bytes.get(name, 0) + int(edge["size"])
    return int(repos_node["totalCount"]), lang_bytes


def summarize_langs(counts: dict[str, int]) -> list[tuple[str, float]]:
    total = sum(counts.values()) or 1
    sorted_langs = sorted(counts.items(), key=lambda x: x[1], reverse=True)
    top_five = [(name, round(val * 100 / total, 1)) for name, val in sorted_langs[:5]]
    other_pct = round(max(0.0, 100.0 - sum(p for _, p in top_five)), 1)
    if other_pct > 0.0:
        top_five.append(("Other", other_pct))
    return top_five


def fetch_github_languages_and_repos(username: str) -> tuple[int, list[tuple[str, float]], str]:
    """Fetch public non-fork repositories and compute language percentages."""
    if GITHUB_TOKEN:
        try:
            public_repos, lang_bytes = fetch_languages_graphql(username)
            if lang_bytes:
                return public_repos, summarize_langs(lang_bytes), "SOURCE BYTES"
        except Exception:
            pass

    user_data = json.loads(fetch_url(f"https://api.github.com/users/{username}"))
    public_repos = int(user_data.get("public_repos", 0))
    repos = json.loads(fetch_url(f"https://api.github.com/users/{username}/repos?per_page=100&sort=updated"))

    non_fork = [r for r in repos if not r.get("fork")]
    lang_bytes: dict[str, int] = {}
    rate_limited = False

    for repo in non_fork:
        langs_url = repo.get("languages_url")
        if not langs_url:
            continue
        try:
            repo_langs = json.loads(fetch_url(langs_url))
            for lang, bcount in repo_langs.items():
                lang_bytes[lang] = lang_bytes.get(lang, 0) + int(bcount)
        except Exception:
            rate_limited = True
            break

    if not rate_limited and lang_bytes:
        return public_repos, summarize_langs(lang_bytes), "SOURCE BYTES"

    repo_counts: dict[str, int] = {}
    for repo in non_fork:
        primary = repo.get("language")
        if primary:
            repo_counts[primary] = repo_counts.get(primary, 0) + 1
    return public_repos, summarize_langs(repo_counts), "PRIMARY REPOS"


def render_stats_svg(
    year_total: int,
    active_days: int,
    current_streak: int,
    longest_streak: int,
    public_repos: int,
    monthly: list[tuple[str, int]],
    langs: list[tuple[str, float]],
    lang_basis: str,
) -> str:
    t = DARK
    sans = "'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"
    mono = "'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"

    max_m = max((v for _, v in monthly), default=1) or 1
    bar_svg = []
    start_x = 36
    bar_w = 22
    gap = 9
    base_y = 200
    max_h = 40
    for idx, (lbl, val) in enumerate(monthly):
        x = start_x + idx * (bar_w + gap)
        h = max(3, int(round((val / max_m) * max_h))) if val > 0 else 2
        y = base_y - h
        fill = t["accent_bright"] if val >= max_m * 0.65 else (t["accent"] if val > 0 else t["track"])
        opacity = "0.95" if val > 0 else "0.5"
        bar_svg.append(
            f'<rect x="{x}" y="{y}" width="{bar_w}" height="{h}" rx="2" fill="{fill}" opacity="{opacity}" />'
            f'<text x="{x + bar_w / 2:.1f}" y="{base_y + 15}" text-anchor="middle" '
            f'font-family="{mono}" font-size="9.5" fill="{t["text_muted"]}">{lbl[0]}</text>'
        )

    seg_x = 466.0
    total_bar_w = 378.0
    seg_svg = []
    legend_svg = []
    for idx, (lang_name, pct) in enumerate(langs):
        color = t["bar_palette"][idx % len(t["bar_palette"])]
        w = max(4.0, (pct / 100.0) * total_bar_w)
        if idx == len(langs) - 1:
            w = max(2.0, (466.0 + total_bar_w) - seg_x)
        seg_svg.append(f'<rect x="{seg_x:.1f}" y="76" width="{w:.1f}" height="8" fill="{color}" />')
        seg_x += w

        col = idx % 2
        row = idx // 2
        lx = 466 + col * 195
        ly = 114 + row * 32
        legend_svg.append(
            f'<circle cx="{lx + 4}" cy="{ly - 4}" r="3.5" fill="{color}" />'
            f'<text x="{lx + 15}" y="{ly}" font-family="{sans}" font-size="12.5" font-weight="500" fill="{t["text_primary"]}">{html.escape(lang_name)}</text>'
            f'<text x="{lx + 174}" y="{ly}" text-anchor="end" font-family="{mono}" font-size="12" fill="{t["text_secondary"]}">{pct:.1f}%</text>'
        )

    updated = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 880 236" width="880" height="236" role="img" aria-label="GitHub telemetry and language distribution for {USERNAME}">
  <defs>
    <linearGradient id="bg-dark" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="{t['bg']}" />
      <stop offset="100%" stop-color="{t['bg_grad']}" />
    </linearGradient>
    <clipPath id="lang-clip-dark">
      <rect x="466" y="76" width="378" height="8" rx="4" />
    </clipPath>
  </defs>

  <rect x="0.5" y="0.5" width="879" height="235" rx="6" fill="url(#bg-dark)" stroke="{t['border']}" />
  <line x1="440" y1="24" x2="440" y2="212" stroke="{t['divider']}" stroke-width="1" />

  <!-- Left Panel: GitHub Telemetry -->
  <text x="36" y="38" font-family="{mono}" font-size="10.5" letter-spacing="1.4" fill="{t['text_muted']}">01 // GITHUB TELEMETRY</text>
  <text x="412" y="38" text-anchor="end" font-family="{mono}" font-size="10" fill="{t['text_muted']}">12M WINDOW</text>

  <text x="36" y="78" font-family="{sans}" font-size="28" font-weight="700" letter-spacing="-0.8" fill="{t['text_primary']}">{year_total:,}</text>
  <text x="36" y="96" font-family="{mono}" font-size="10.5" fill="{t['text_secondary']}">Contributions</text>

  <text x="164" y="78" font-family="{sans}" font-size="28" font-weight="700" letter-spacing="-0.8" fill="{t['text_primary']}">{active_days}</text>
  <text x="164" y="96" font-family="{mono}" font-size="10.5" fill="{t['text_secondary']}">Active Days</text>

  <text x="276" y="78" font-family="{sans}" font-size="28" font-weight="700" letter-spacing="-0.8" fill="{t['accent_bright']}">{longest_streak}d</text>
  <text x="276" y="96" font-family="{mono}" font-size="10.5" fill="{t['text_secondary']}">Max Streak</text>

  <text x="368" y="78" font-family="{sans}" font-size="28" font-weight="700" letter-spacing="-0.8" fill="{t['text_primary']}">{public_repos}</text>
  <text x="368" y="96" font-family="{mono}" font-size="10.5" fill="{t['text_secondary']}">Repos</text>

  <line x1="36" y1="118" x2="412" y2="118" stroke="{t['divider']}" stroke-width="1" />
  <text x="36" y="138" font-family="{mono}" font-size="10" letter-spacing="1.1" fill="{t['text_muted']}">MONTHLY CADENCE</text>
  <text x="412" y="138" text-anchor="end" font-family="{mono}" font-size="10" fill="{t['text_secondary']}">CURRENT STREAK: {current_streak}d</text>

  {''.join(bar_svg)}

  <!-- Right Panel: Language Distribution -->
  <text x="466" y="38" font-family="{mono}" font-size="10.5" letter-spacing="1.4" fill="{t['text_muted']}">02 // LANGUAGE DISTRIBUTION</text>
  <text x="844" y="38" text-anchor="end" font-family="{mono}" font-size="10" fill="{t['text_muted']}">{lang_basis}</text>

  <rect x="466" y="76" width="378" height="8" rx="4" fill="{t['track']}" />
  <g clip-path="url(#lang-clip-dark)">
    {''.join(seg_svg)}
  </g>

  {''.join(legend_svg)}

  <line x1="466" y1="198" x2="844" y2="198" stroke="{t['divider']}" stroke-width="1" />
  <text x="466" y="216" font-family="{mono}" font-size="9.5" fill="{t['text_muted']}">SOURCE: GITHUB PUBLIC API &amp; CALENDAR</text>
  <text x="844" y="216" text-anchor="end" font-family="{mono}" font-size="9.5" fill="{t['text_muted']}">SYNC {updated}</text>
</svg>
"""


def render_initial_snake_svg(days: list[tuple[str, int, int]]) -> str:
    """Seed initial contribution grid SVG so README renders cleanly before Platane/snk runs."""
    t = DARK
    mono = "'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
    cells = days[-371:]
    cell_size = 12
    gap = 3.5
    ox = 28.0
    oy = 26.0

    rects = []
    for idx, (_, level, _) in enumerate(cells):
        col = idx // 7
        row = idx % 7
        x = ox + col * (cell_size + gap)
        y = oy + row * (cell_size + gap)
        fill = t["cal_levels"][min(4, max(0, level))]
        rects.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{cell_size}" height="{cell_size}" rx="2" fill="{fill}" />')

    y_mid = oy + 3 * (cell_size + gap) + cell_size / 2
    x_end = ox + 52 * (cell_size + gap) + cell_size / 2

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 880 166" width="880" height="166" role="img" aria-label="Contribution grid visualization for {USERNAME}">
  <rect x="0.5" y="0.5" width="879" height="165" rx="6" fill="{t['bg']}" stroke="{t['border']}" />
  {''.join(rects)}
  <g>
    <rect x="-48" y="{y_mid - 4:.1f}" width="44" height="8" rx="4" fill="{t['snake']}" opacity="0.85">
      <animate attributeName="x" from="28" to="{x_end - 36:.1f}" dur="7s" repeatCount="indefinite" />
    </rect>
    <circle cx="-4" cy="{y_mid:.1f}" r="5" fill="{t['accent_bright']}">
      <animate attributeName="cx" from="72" to="{x_end:.1f}" dur="7s" repeatCount="indefinite" />
    </circle>
  </g>
  <text x="844" y="152" text-anchor="end" font-family="{mono}" font-size="9.5" fill="{t['text_muted']}">CONTRIBUTION GRID // {USERNAME.upper()}</text>
</svg>
"""


def main() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    year_total, days = fetch_contributions(USERNAME)
    active_days, current_streak, longest_streak = compute_streaks(days)
    monthly = compute_monthly_activity(days)
    public_repos, langs, lang_basis = fetch_github_languages_and_repos(USERNAME)

    stats_svg = render_stats_svg(
        year_total,
        active_days,
        current_streak,
        longest_streak,
        public_repos,
        monthly,
        langs,
        lang_basis,
    )
    (ASSETS_DIR / "stats-dark.svg").write_text(stats_svg, encoding="utf-8")
    (ASSETS_DIR / "snake-dark.svg").write_text(render_initial_snake_svg(days), encoding="utf-8")

    print(
        f"Generated dark stats ({lang_basis}) for {USERNAME}: {year_total} contribs, "
        f"{active_days} active days, {current_streak}d/{longest_streak}d streaks, {public_repos} repos."
    )


if __name__ == "__main__":
    main()
