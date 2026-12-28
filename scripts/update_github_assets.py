#!/usr/bin/env python3
"""Generate profile statistics SVGs from GitHub's public profile and REST API."""

from __future__ import annotations

import html
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import date, timedelta
from html.parser import HTMLParser
from pathlib import Path


USERNAME = "codecrafter34"
ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
COLORS = ["#17152B", "#342452", "#584078", "#8A62B8", "#C28BEB"]


class ContributionCalendarParser:
    def __init__(self) -> None:
        self.cells: dict[str, int] = {}
        self.ids: dict[str, str] = {}
        self.active_tooltip: str | None = None
        self.tooltip_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "td" and attributes.get("data-date"):
            cell_date = attributes["data-date"]
            cell_id = attributes.get("id")
            self.cells[cell_date] = 0
            if cell_id:
                self.ids[cell_id] = cell_date
        elif tag == "tool-tip":
            cell_date = self.ids.get(attributes.get("for", ""))
            if cell_date:
                self.active_tooltip = cell_date
                self.tooltip_text = []

    def handle_data(self, data: str) -> None:
        if self.active_tooltip is not None:
            self.tooltip_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "tool-tip" and self.active_tooltip is not None:
            label = " ".join("".join(self.tooltip_text).split())
            match = re.search(r"([\d,]+)\s+contributions?", label)
            if match:
                self.cells[self.active_tooltip] = int(match.group(1).replace(",", ""))
            elif "no contributions" not in label.lower():
                raise ValueError(f"Unrecognized GitHub contribution label: {label!r}")
            self.active_tooltip = None
            self.tooltip_text = []


class CalendarHTMLParser(HTMLParser):
    """HTMLParser adapter that forwards events to the small calendar parser."""

    def __init__(self) -> None:
        super().__init__()
        self.calendar = ContributionCalendarParser()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.calendar.handle_starttag(tag, attrs)

    def handle_data(self, data: str) -> None:
        self.calendar.handle_data(data)

    def handle_endtag(self, tag: str) -> None:
        self.calendar.handle_endtag(tag)


def fetch(url: str, *, github_api: bool = False) -> bytes:
    headers = {"User-Agent": "codecrafter34-profile-assets/1.0"}
    if github_api:
        headers["Accept"] = "application/vnd.github+json"
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.read()
    except (urllib.error.URLError, TimeoutError) as error:
        raise RuntimeError(f"Could not fetch {url}: {error}") from error


def load_contributions() -> list[tuple[date, int]]:
    parser = CalendarHTMLParser()
    parser.feed(fetch(f"https://github.com/users/{USERNAME}/contributions").decode("utf-8"))
    if not parser.calendar.cells:
        raise ValueError("GitHub returned no contribution calendar cells.")
    return [(date.fromisoformat(day), count) for day, count in sorted(parser.calendar.cells.items())]


def load_profile() -> tuple[int, int, list[dict[str, object]]]:
    base = "https://api.github.com"
    profile = json.loads(fetch(f"{base}/users/{USERNAME}", github_api=True))
    repositories: list[dict[str, object]] = []
    page = 1
    while page <= 10:
        query = urllib.parse.urlencode({"type": "owner", "sort": "updated", "per_page": 100, "page": page})
        result = json.loads(fetch(f"{base}/users/{USERNAME}/repos?{query}", github_api=True))
        if not isinstance(result, list):
            raise ValueError("GitHub returned an unexpected repository response.")
        repositories.extend(
            repository
            for repository in result
            if not repository.get("fork") and not repository.get("archived")
        )
        if len(result) < 100:
            break
        page += 1

    languages: defaultdict[str, int] = defaultdict(int)
    for repository in repositories[:25]:
        language_url = repository.get("languages_url")
        if not isinstance(language_url, str):
            continue
        language_data = json.loads(fetch(language_url, github_api=True))
        for language, byte_count in language_data.items():
            if isinstance(byte_count, int):
                languages[language] += byte_count

    return (
        int(profile.get("public_repos", 0)),
        int(profile.get("followers", 0)),
        sorted(languages.items(), key=lambda item: item[1], reverse=True)[:6],
    )


def streaks(contributions: list[tuple[date, int]]) -> tuple[int, int, int]:
    counts = dict(contributions)
    best = run = 0
    previous: date | None = None
    for day, count in contributions:
        if count and previous == day - timedelta(days=1):
            run += 1
        elif count:
            run = 1
        else:
            run = 0
        best = max(best, run)
        previous = day

    today = date.today()
    cursor = today if counts.get(today, 0) else today - timedelta(days=1)
    current = 0
    while counts.get(cursor, 0):
        current += 1
        cursor -= timedelta(days=1)
    return sum(counts.values()), current, best


def svg_header(width: int, height: int, title: str, description: str) -> list[str]:
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" fill="none" role="img" aria-labelledby="title desc">',
        f"  <title id=\"title\">{html.escape(title)}</title>",
        f"  <desc id=\"desc\">{html.escape(description)}</desc>",
        '  <defs><linearGradient id="accent" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#55E6F2"/><stop offset=".52" stop-color="#9A7BFF"/><stop offset="1" stop-color="#F472B6"/></linearGradient></defs>',
        '  <rect width="100%" height="100%" rx="18" fill="#100F20" stroke="#3B3156"/>',
    ]


def text(x: int, y: int, value: str, *, size: int = 12, color: str = "#E9E4F5", weight: int = 400) -> str:
    return (
        f'<text x="{x}" y="{y}" fill="{color}" font-family="Inter,Segoe UI,Arial,sans-serif" '
        f'font-size="{size}" font-weight="{weight}">{html.escape(value)}</text>'
    )


def contribution_cells(contributions: list[tuple[date, int]], *, x: int, y: int, cell: int, gap: int) -> list[str]:
    first_day = contributions[0][0]
    output: list[str] = []
    for day, count in contributions:
        column = (day - first_day).days // 7
        row = day.weekday()
        color = COLORS[min(4, (count.bit_length() if count else 0))]
        output.append(
            f'<rect x="{x + column * (cell + gap)}" y="{y + row * (cell + gap)}" '
            f'width="{cell}" height="{cell}" rx="2" fill="{color}"/>'
        )
    return output


def write_stats(contributions: list[tuple[date, int]], public_repos: int, followers: int) -> None:
    total, current, longest = streaks(contributions)
    output = svg_header(
        1100,
        304,
        "GitHub activity and contribution streaks",
        f"{total} contributions in the last year, {current} day current streak, {longest} day longest streak.",
    )
    output += [
        f"  {text(30, 32, 'GITHUB ACTIVITY', size=12, color='#AAA2C0', weight=600)}",
        f"  {text(1070, 32, 'LAST 365 DAYS', size=10, color='#827B9D', weight=500)}",
    ]
    metrics = [
        ("CONTRIBUTIONS", str(total)),
        ("CURRENT STREAK", f"{current} days"),
        ("LONGEST STREAK", f"{longest} days"),
        ("PUBLIC REPOS", str(public_repos)),
        ("FOLLOWERS", str(followers)),
    ]
    for index, (label, value) in enumerate(metrics):
        x = 30 + index * 210
        output.extend(
            [
                f"  {text(x, 75, label, size=9, color='#8F87A9', weight=600)}",
                f'  <text x="{x}" y="105" fill="#F6F2FF" font-family="Inter,Segoe UI,Arial,sans-serif" font-size="23" font-weight="650">{html.escape(value)}</text>',
            ]
        )
    output.append('  <path d="M30 124H1070" stroke="#302943"/>')
    output.extend(f"  {cell}" for cell in contribution_cells(contributions, x=32, y=145, cell=14, gap=5))
    output.extend(
        [
            f"  {text(30, 298, contributions[0][0].strftime('%b %Y'), size=9, color='#827B9D')}",
            f"  {text(1010, 298, contributions[-1][0].strftime('%b %Y'), size=9, color='#827B9D')}",
            "</svg>",
        ]
    )
    (ASSETS / "github-stats.svg").write_text("\n".join(output) + "\n", encoding="utf-8")


def write_languages(languages: list[tuple[str, int]]) -> None:
    output = svg_header(
        1100,
        176,
        "Most-used languages across recent public GitHub repositories",
        "Language share by bytes in up to 25 recently updated, non-fork, non-archived public repositories.",
    )
    output.append(f"  {text(30, 32, 'LANGUAGE MIX', size=12, color='#AAA2C0', weight=600)}")
    output.append(f"  {text(1070, 32, 'TOP 25 RECENT PUBLIC REPOSITORIES · BYTES', size=9, color='#827B9D', weight=500)}")
    total = sum(count for _, count in languages) or 1
    bar_x, bar_y, bar_width, bar_height = 30, 56, 1040, 10
    cursor = bar_x
    palette = ["#55E6F2", "#9A7BFF", "#F472B6", "#6EE7B7", "#F6C177", "#7CA9FF"]
    for index, (_, count) in enumerate(languages):
        segment = bar_width * count / total
        output.append(
            f'<rect x="{cursor:.1f}" y="{bar_y}" width="{segment:.1f}" height="{bar_height}" '
            f'rx="5" fill="{palette[index % len(palette)]}"/>'
        )
        cursor += segment
    if not languages:
        output.append(f'<rect x="{bar_x}" y="{bar_y}" width="{bar_width}" height="{bar_height}" rx="5" fill="#302943"/>')
        output.append(f"  {text(30, 91, 'No public repository language data was available.', size=11, color='#B8B0CA')}")
    else:
        for index, (language, count) in enumerate(languages):
            x = 32 + (index % 3) * 350
            y = 103 + (index // 3) * 34
            percentage = count / total * 100
            output.append(f'<circle cx="{x}" cy="{y - 4}" r="4" fill="{palette[index % len(palette)]}"/>')
            output.append(
                f'  <text x="{x + 13}" y="{y}" fill="#E9E4F5" font-family="Inter,Segoe UI,Arial,sans-serif" '
                f'font-size="12">{html.escape(language)}</text>'
            )
            output.append(
                f'  <text x="{x + 316}" y="{y}" text-anchor="end" fill="#A9A1BD" '
                f'font-family="Inter,Segoe UI,Arial,sans-serif" font-size="11">{percentage:.1f}%</text>'
            )
    output.append("</svg>")
    (ASSETS / "top-languages.svg").write_text("\n".join(output) + "\n", encoding="utf-8")


def write_snake(contributions: list[tuple[date, int]]) -> None:
    first_day = contributions[0][0]
    columns = (len(contributions) + 6) // 7
    cell, gap = 12, 5
    grid_width = columns * (cell + gap) - gap
    start_x = max(28, (1100 - grid_width) // 2)
    start_y = 51
    output = svg_header(
        1100,
        188,
        "Animated GitHub contribution snake",
        "An animated gradient snake travels across the GitHub contribution calendar.",
    )
    output.extend(
        [
            f"  {text(30, 30, 'CONTRIBUTION SNAKE', size=11, color='#AAA2C0', weight=600)}",
            '  <path id="snake-path" d="',
        ]
    )
    path_points: list[str] = []
    for row in range(7):
        indices = range(columns) if row % 2 == 0 else range(columns - 1, -1, -1)
        for column in indices:
            px = start_x + column * (cell + gap) + cell / 2
            py = start_y + row * (cell + gap) + cell / 2
            path_points.append(f"{px:g} {py:g}")
    output.append("    M" + " L".join(path_points))
    output.append('  " fill="none" stroke="url(#accent)" stroke-width="4" stroke-linecap="round" stroke-linejoin="round" opacity=".68"/>')
    output.extend(
        f"  {item}"
        for item in contribution_cells(contributions, x=start_x, y=start_y, cell=cell, gap=gap)
    )
    output.extend(
        [
            '  <path d="M',
            "    " + " L".join(path_points),
            '" fill="none" stroke="url(#accent)" stroke-opacity=".26" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
            '  <circle r="5" fill="#F7F1FF" stroke="#55E6F2" stroke-width="2">',
            '    <animateMotion dur="22s" repeatCount="indefinite"><mpath href="#snake-path"/></animateMotion>',
            "  </circle>",
            "</svg>",
        ]
    )
    (ASSETS / "contribution-snake.svg").write_text("\n".join(output) + "\n", encoding="utf-8")


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    contributions = load_contributions()
    public_repos, followers, languages = load_profile()
    write_stats(contributions, public_repos, followers)
    write_languages(languages)
    write_snake(contributions)
    print(
        f"Generated GitHub SVGs from {len(contributions)} contribution days, "
        f"{public_repos} public repositories, and {len(languages)} language totals."
    )


if __name__ == "__main__":
    main()
