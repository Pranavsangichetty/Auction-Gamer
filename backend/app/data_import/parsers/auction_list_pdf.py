"""Parse the official TATA IPL 2026 auction list PDF into structured rows.

The PDF text layer sometimes fuses adjacent cells (for example '08/07/199134' for DOB and
age). The row grammar below is strict: any row it cannot parse is reported as an error,
never guessed.
"""

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from pypdf import PdfReader

TEAM_CODES = ("CSK", "DC", "GT", "KKR", "LSG", "MI", "PBKS", "RR", "RCB", "SRH")

# Countries that appear in IPL registrations. A country not listed is a parse error.
COUNTRIES = (
    "India",
    "Australia",
    "England",
    "New Zealand",
    "South Africa",
    "Sri Lanka",
    "West Indies",
    "Afghanistan",
    "Bangladesh",
    "Zimbabwe",
    "Ireland",
    "Netherlands",
    "Scotland",
    "USA",
    "United States of America",
    "UAE",
    "Namibia",
    "Nepal",
    "Oman",
    "Canada",
    "Italy",
    "Pakistan",
    "Hong Kong",
    "Wales",
    "Malaysia",
    "Singapore",
    "Kenya",
    "Uganda",
)
_COUNTRY_RE = "|".join(re.escape(c) for c in sorted(COUNTRIES, key=len, reverse=True))

_ROW = re.compile(
    rf"^(?P<sr>\d+) (?P<set_no>\d+) (?P<set_code>[A-Z]+\d+) ?(?P<name>.+?) "
    rf"(?P<country>{_COUNTRY_RE})(?: (?P<state>[A-Z]{{2,6}}))? ?"
    r"(?P<dob>\d{2}/\d{2}/\d{4}) ?(?P<age>\d{2}) ?"
    r"(?P<spec>BATTER|BOWLER|ALL-ROUNDER|WICKETKEEPER) ?(?P<hand>LHB|RHB)? ?"
    r"(?P<mid>.*?) ?(?P<cu>Uncapped|Capped|Associate) ?(?P<price>\d+) ?(?P<surname>\S.*?)\s*$"
)
_BOWLING = re.compile(r"^((?:RIGHT|LEFT) ARM(?: [A-Z][a-z]+)+)")
_TEAM = re.compile(rf"\b({'|'.join(TEAM_CODES)})\b")

ROLE_MAP = {
    "BATTER": "BATTER",
    "BOWLER": "BOWLER",
    "ALL-ROUNDER": "ALL_ROUNDER",
    "WICKETKEEPER": "WICKETKEEPER",
}
CAPPED_MAP = {"Capped": "CAPPED", "Uncapped": "UNCAPPED", "Associate": "ASSOCIATE"}


@dataclass(frozen=True)
class AuctionListRow:
    list_sr_no: int
    set_no: int
    set_code: str
    full_name: str
    first_name: str | None
    surname: str
    country: str
    state_association: str | None
    date_of_birth: date
    age_on_list: int
    primary_role: str
    batting_style: str | None
    bowling_style: str | None
    previous_team_code: str | None
    capped_status: str
    reserve_price_lakh: int
    raw_line: str


def _split_name(name: str, surname: str) -> str | None:
    if name.lower().endswith(surname.lower()) and len(name) > len(surname):
        return name[: -len(surname)].strip() or None
    return None


def parse_line(line: str) -> AuctionListRow:
    match = _ROW.match(line.strip())
    if not match:
        raise ValueError(f"Unparseable auction list row: {line!r}")
    g = match.groupdict()
    mid = (g["mid"] or "").strip()
    bowling = _BOWLING.match(mid)
    team = _TEAM.search(mid)
    name = re.sub(r"\s+", " ", g["name"]).strip()
    surname = g["surname"].strip()
    if g["state"] and g["country"] != "India":
        raise ValueError(f"State association on a non-Indian row: {line!r}")
    day, month, year = (int(p) for p in g["dob"].split("/"))
    return AuctionListRow(
        list_sr_no=int(g["sr"]),
        set_no=int(g["set_no"]),
        set_code=g["set_code"],
        full_name=name,
        first_name=_split_name(name, surname),
        surname=surname,
        country=g["country"],
        state_association=g["state"],
        date_of_birth=date(year, month, day),
        age_on_list=int(g["age"]),
        primary_role=ROLE_MAP[g["spec"]],
        batting_style=g["hand"],
        bowling_style=bowling.group(1) if bowling else None,
        previous_team_code=team.group(1) if team else None,
        capped_status=CAPPED_MAP[g["cu"]],
        reserve_price_lakh=int(g["price"]),
        raw_line=line.strip(),
    )


def parse(path: Path) -> tuple[list[AuctionListRow], list[str]]:
    reader = PdfReader(str(path))
    rows: list[AuctionListRow] = []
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
