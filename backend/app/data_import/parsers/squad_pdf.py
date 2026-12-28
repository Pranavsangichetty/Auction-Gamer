"""Parse the official retained ('Playing Squad') and released player PDFs.

Both PDFs lay out ten franchise columns in two blocks of five. Text fragments are grouped
by their page coordinates. Column-to-franchise assignment follows the logo order printed
in the documents and is then proven by reconciling every column's player count, overseas
count and spend against the official retention announcement table.
"""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from pypdf import PdfReader

TOP_BLOCK = ("CSK", "DC", "GT", "KKR", "LSG")
BOTTOM_BLOCK = ("MI", "PBKS", "RR", "RCB", "SRH")
# A column's deduction values sit just right of its 'Deduction' header; the next column's
# names (and the '*' overseas marker) start well after that.
DEDUCTION_MARGIN = 25.0
_NUMBER = re.compile(r"^\d+$")
_SPACES = re.compile(r"\s+")


@dataclass
class SquadEntry:
    name: str
    is_overseas: bool
    deduction_lakh: int


@dataclass
class FranchiseColumn:
    code: str
    entries: list[SquadEntry] = field(default_factory=list)
    footer: dict[str, int] = field(default_factory=dict)


def _column_index(x: float, edges: list[float]) -> int:
    index = 0
    for i, edge in enumerate(edges):
        if x >= edge:
            index = i
    return index


def _fragments(path: Path) -> list[tuple[float, float, str]]:
    reader = PdfReader(str(path))
    frags: list[tuple[float, float, str]] = []

    def visit(text, cm, tm, _font, _size):
        if text.strip():
            frags.append(
                (
                    round(tm[5] * cm[3] + cm[5], 1),
                    round(tm[4] * cm[0] + cm[4], 1),
                    _SPACES.sub(" ", text.strip()),
                )
            )

    reader.pages[0].extract_text(visitor_text=visit)
    return frags


FOOTER_LABELS = {
    "No of Players": "players",
    "No of Overseas Players": "overseas",
    "Total money spent": "total_spent_lakh",
    "Salary cap available": "cap_available_lakh",
}


def parse(path: Path) -> tuple[dict[str, FranchiseColumn], list[str]]:
    frags = _fragments(path)
    rows: dict[float, list[tuple[float, str]]] = defaultdict(list)
    for y, x, text in frags:
        rows[y].append((x, text.strip()))

    # The block boundary is the second header row containing 'Player'/'Deduction' labels.
    header_ys = sorted(
        (y for y, items in rows.items() if sum(t == "Deduction" for _, t in items) == 5),
        reverse=True,
    )
    if len(header_ys) != 2:
        return {}, [f"Expected 2 header rows, found {len(header_ys)}"]
    top_header, bottom_header = header_ys
    deduction_x = sorted(x for x, t in rows[top_header] if t == "Deduction")
    edges = [0.0] + [x + DEDUCTION_MARGIN for x in deduction_x[:-1]]

    columns = {code: FranchiseColumn(code) for code in TOP_BLOCK + BOTTOM_BLOCK}
    errors: list[str] = []
    for y in sorted(rows, reverse=True):
        if y >= top_header or y == bottom_header:
            continue
        block = TOP_BLOCK if y > bottom_header else BOTTOM_BLOCK
        cells: dict[int, list[tuple[float, str]]] = defaultdict(list)
        for x, text in sorted(rows[y]):
            cells[_column_index(x, edges)].append((x, text))
        for idx, items in cells.items():
            texts = [t for _, t in items]
            joined = " ".join(texts)
            code = block[idx]
            label = next((k for k in FOOTER_LABELS if joined.startswith(k)), None)
            if label:
                number = texts[-1]
                if _NUMBER.match(number):
                    columns[code].footer[FOOTER_LABELS[label]] = int(number)
                continue
            if joined in {"Player", "Deduction", "Player Deduction"} or joined.startswith("* ="):
                continue
            overseas = texts[0] == "*"
            body = texts[1:] if overseas else texts
            if len(body) < 2 or not _NUMBER.match(body[-1]):
                errors.append(f"{code}: unparsed cell {joined!r}")
                continue
            name = " ".join(body[:-1]).strip()
            if not name:
                errors.append(f"{code}: missing name in {joined!r}")
                continue
            columns[code].entries.append(SquadEntry(name, overseas, int(body[-1])))
    return columns, errors
