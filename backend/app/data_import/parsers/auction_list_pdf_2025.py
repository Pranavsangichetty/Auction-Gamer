"""Parse the official TATA IPL 2025 auction list PDF (dated 19.11.24) into structured rows.

The 2025 layout differs from 2026: it adds Test, ODI and T20 caps, previous IPL teams, the 2024
team, 2024 IPL caps and a trailing RTM column. It also has no separate surname column. Reusing
the 2026 grammar silently read a caps column as the reserve price, so 2025 has its own grammar.

The row is anchored at its end: capped status, then the reserve price in lakh, then an optional
RTM franchise. A reserve price outside the officially published brackets is an error, never a
guess. Names are kept whole because the text layer does not mark the first name and surname
boundary.
"""

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from pypdf import PdfReader

from app.data_import.parsers.auction_list_pdf import _COUNTRY_RE, CAPPED_MAP, ROLE_MAP, TEAM_CODES

# Reserve price brackets published in the official 2025 auction list announcement (lakh).
RESERVE_BRACKETS_LAKH = (30, 40, 50, 75, 100, 125, 150, 200)
_TEAMS = "|".join(TEAM_CODES)

_ROW = re.compile(
    rf"^(?P<sr>\d+) (?P<set_no>\d+) (?P<set_code>[A-Z]+\d+) ?(?P<name>.+?) "
    rf"(?P<country>{_COUNTRY_RE})(?: (?P<state>[A-Z]{{2,6}}))? ?"
    r"(?P<dob>\d{2}/\d{2}/\d{4}) ?(?P<age>\d{2}) ?"
    r"(?P<spec>BATTER|BOWLER|ALL-ROUNDER|WICKETKEEPER) ?(?P<hand>LHB|RHB)? ?"
    rf"(?P<mid>.*?) ?(?P<cu>Uncapped|Capped|Associate) (?P<price>\d+)"
    rf"(?: (?P<rtm>{_TEAMS}))?\s*$"
)
_BOWLING = re.compile(r"^((?:RIGHT|LEFT) ARM(?: [A-Z][a-z]+)+)")
# The 2024 team sits directly before the optional 2024 IPL caps count and the capped status.
_TEAM_2024 = re.compile(rf"(?:^|[ ,])({_TEAMS})(?: \d+)?$")


@dataclass(frozen=True)
class AuctionListRow2025:
    list_sr_no: int
    set_no: int
    set_code: str
    full_name: str
    country: str
    state_association: str | None
    date_of_birth: date
    age_on_list: int
    primary_role: str
    batting_style: str | None
    bowling_style: str | None
    team_2024_code: str | None
    capped_status: str
    reserve_price_lakh: int
    rtm_franchise_code: str | None
    raw_line: str


def parse_line(line: str) -> AuctionListRow2025:
    match = _ROW.match(line.strip())
    if not match:
        raise ValueError(f"Unparseable auction list row: {line!r}")
    g = match.groupdict()
    price = int(g["price"])
    if price not in RESERVE_BRACKETS_LAKH:
        raise ValueError(f"Reserve price {price} lakh is not a published bracket: {line!r}")
    if g["state"] and g["country"] != "India":
        raise ValueError(f"State association on a non-Indian row: {line!r}")
    mid = (g["mid"] or "").strip()
    bowling = _BOWLING.match(mid)
    team = _TEAM_2024.search(mid)
    day, month, year = (int(p) for p in g["dob"].split("/"))
    return AuctionListRow2025(
        list_sr_no=int(g["sr"]),
        set_no=int(g["set_no"]),
        set_code=g["set_code"],
        full_name=re.sub(r"\s+", " ", g["name"]).strip(),
        country=g["country"],
        state_association=g["state"],
        date_of_birth=date(year, month, day),
        age_on_list=int(g["age"]),
        primary_role=ROLE_MAP[g["spec"]],
        batting_style=g["hand"],
        bowling_style=bowling.group(1) if bowling else None,
        team_2024_code=team.group(1) if team else None,
        capped_status=CAPPED_MAP[g["cu"]],
        reserve_price_lakh=price,
        rtm_franchise_code=g["rtm"],
        raw_line=line.strip(),
    )


def parse(path: Path) -> tuple[list[AuctionListRow2025], list[str]]:
    reader = PdfReader(str(path))
    rows: list[AuctionListRow2025] = []
    errors: list[str] = []
    for page in reader.pages:
        for line in page.extract_text().splitlines():
            if not re.match(r"^\d+ \d+ [A-Z]+\d+", line):
                continue
            try:
                rows.append(parse_line(line))
            except ValueError as exc:
                errors.append(str(exc))
    return rows, errors
