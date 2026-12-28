"""Parse official iplt20.com HTML pages: article tables, embedded auction data and figures."""

import html
import json
import re
from pathlib import Path

_TAG = re.compile(r"<[^>]+>")


def _text(fragment: str) -> str:
    return html.unescape(_TAG.sub("", fragment)).strip()


def table_rows(page_html: str) -> list[list[str]]:
    rows = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page_html, flags=re.S):
        cells = [_text(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, flags=re.S)]
        if cells:
            rows.append(cells)
    return rows


def date_published(page_html: str) -> str | None:
    match = re.search(r'"datePublished"\s*:\s*"([^"]+)"', page_html)
    return match.group(1) if match else None


def visible_text(page_html: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(_TAG.sub(" ", page_html)))


def meta_description(page_html: str) -> str | None:
    match = re.search(r'<meta name="description" content="([^"]*)"', page_html)
    return html.unescape(match.group(1)) if match else None


def _flight_text(page_html: str) -> str:
    chunks = re.findall(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)', page_html, flags=re.S)
    return "".join(json.loads('"' + c + '"') for c in chunks)


def embedded_auction_players(page_html: str) -> list[dict]:
    """Structured player records the official auction page embeds for its own rendering."""
    text = _flight_text(page_html)
    decoder = json.JSONDecoder()
    found: dict[tuple[str, str], dict] = {}
    for match in re.finditer(r'\{"id":"[^"]+"(?:,"cricvizId":"[^"]*")?,"displayName"', text):
        obj, _ = decoder.raw_decode(text[match.start() :])
        if "status" in obj:
            found[(obj["id"], obj["status"])] = obj
    return list(found.values())


def team_purses(page_html: str) -> list[tuple[str, str, int, int]]:
    """Post-auction 'Team Purses' tiles: (franchise code, crore text, players, overseas)."""
    tiles = []
    for code, body in re.findall(
        r'href="/auction/2026/teams\?team=([A-Z]+)"[^>]*>(.*?)</a>', page_html, flags=re.S
    ):
        text = re.sub(r"\s+", " ", _text(body))
        match = re.search(r"₹([\d.]+) ?Cr ?(\d+) ?players[ •·]*(\d+) ?overseas", text)
        if match:
            tiles.append((code, match.group(1), int(match.group(2)), int(match.group(3))))
    return sorted(set(tiles))


def stat_tile(page_html: str, label: str) -> str | None:
    text = visible_text(page_html)
    match = re.search(re.escape(label) + r" (₹?[\d.,]+(?: Cr)?)", text)
    return match.group(1) if match else None


def team_slugs(page_html: str) -> set[str]:
    """Franchise profile slugs linked from the official teams page."""
    return set(re.findall(r'href="/teams/([a-z\-]+)"', page_html))


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")
