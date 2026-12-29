"""Registry of the official sources used for the IPL datasets (2026 and 2025).

Raw documents are cached locally under data/_source_cache/ (git-ignored) and are never
committed or redistributed: the BCCI terms of use prohibit reproducing site content.
Only source URLs, checksums and extracted factual records are kept in the repository.
"""

import hashlib
import urllib.request
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

BCCI_TERMS_NOTE = (
    "BCCI terms of use (https://www.iplt20.com/terms-and-conditions) prohibit reproducing "
    "or redistributing site content. Raw file kept only in the local git-ignored cache; "
    "the repository stores the URL, checksum and extracted facts."
)


@dataclass(frozen=True)
class SourceDoc:
    code: str
    title: str
    publisher: str
    url: str
    source_kind: str
    content_type: str
    cache_name: str
    published_on: date | None


IPL_2026_SOURCES: tuple[SourceDoc, ...] = (
    SourceDoc(
        "ipl2026_retentions_article",
        "TATA IPL 2026 Player Retentions Announced",
        "IPL (BCCI)",
        "https://www.iplt20.com/news/article/tata-ipl-2026-player-retentions-announced",
        "official",
        "text/html",
        "retentions.html",
        date(2025, 11, 15),
    ),
    SourceDoc(
        "ipl2026_playing_squads_pdf",
        "TATA IPL 2026 - Playing Squad (15.11.2025)",
        "IPL (BCCI)",
        "https://www.iplt20.com/cms/files/jot2qw8s50z1/1LXGg547XOLG4WJIDs5zXj/"
        "522255a812aba04723a2557714749115/TATA_IPL_2026_-_Playing_Squad_-_15.11.2025.pdf",
        "official",
        "application/pdf",
        "playing_squads_2026.pdf",
        date(2025, 11, 15),
    ),
    SourceDoc(
        "ipl2026_released_players_pdf",
        "TATA IPL 2026 - Released Players (15.11.25)",
        "IPL (BCCI)",
        "https://www.iplt20.com/cms/files/jot2qw8s50z1/3ktlJnNMVp2mOEona5XIxx/"
        "2d3886a5887f1cb1f214e0821eb371ea/TATA_IPL_2026_-_Released_Players.15.11.25.pdf",
        "official",
        "application/pdf",
        "released_players_2026.pdf",
        date(2025, 11, 15),
    ),
    SourceDoc(
        "ipl2026_auction_list_article",
        "TATA IPL 2026 Player Auction List Announced",
        "IPL (BCCI)",
        "https://www.iplt20.com/news/article/tata-ipl-2026-player-auction-list-announced",
        "official",
        "text/html",
        "auction_list_article.html",
        date(2025, 12, 9),
    ),
    SourceDoc(
        "ipl2026_auction_list_pdf",
        "TATA IPL 2026 - Auction List (9.12.25)",
        "IPL (BCCI)",
        "https://www.iplt20.com/cms/files/jot2qw8s50z1/6I7aEzrceYYpeUVi2qZm3/"
        "ce1814c9d6d5b2a8e112f45202804884/TATA-IPL-2026-Auction-List-8.12.25.pdf",
        "official",
        "application/pdf",
        "auction_list_2026.pdf",
        date(2025, 12, 9),
    ),
    SourceDoc(
        "ipl2026_auction_sold_page",
        "TATA IPL Auction 2026 - Sold",
        "IPL (BCCI)",
        "https://www.iplt20.com/auction/2026/sold",
        "official",
        "text/html",
        "sold.html",
        None,
    ),
    SourceDoc(
        "ipl2026_auction_overview_page",
        "TATA IPL Auction 2026 - Overview",
        "IPL (BCCI)",
        "https://www.iplt20.com/auction/2026",
        "official",
        "text/html",
        "overview.html",
        None,
    ),
    SourceDoc(
        "ipl_teams_page",
        "IPL Teams",
        "IPL (BCCI)",
        "https://www.iplt20.com/teams",
        "official",
        "text/html",
        "teams.html",
        None,
    ),
)

SOURCES_BY_CODE = {s.code: s for s in IPL_2026_SOURCES}

# IPL 2025 mega auction. No official 2025 retention announcement was found on iplt20.com, so
# per-franchise retention figures come from the official auction overview's embedded team
# totals and the names of retained players are not available from these sources.
IPL_2025_SOURCES: tuple[SourceDoc, ...] = (
    SourceDoc(
        "ipl2025_auction_list_article",
        "TATA IPL 2025 Player Auction List Announced",
        "IPL (BCCI)",
        "https://www.iplt20.com/news/article/tata-ipl-2025-player-auction-list-announced",
        "official",
        "text/html",
        "auction_list_article_2025.html",
        date(2024, 11, 15),
    ),
    SourceDoc(
        "ipl2025_auction_list_pdf",
        "TATA IPL 2025 Auction List (19.11.24)",
        "IPL (BCCI)",
        "https://www.iplt20.com/cms/files/jot2qw8s50z1/6E2lO7kLr5D84oVOWK5ObY/"
        "528abc7f4c308e5454e22988a2081107/IPL_2025_Auction_List_Nov_19.pdf",
        "official",
        "application/pdf",
        "auction_list_2025.pdf",
        date(2024, 11, 19),
    ),
    SourceDoc(
        "ipl2025_auction_overview_page",
        "TATA IPL Auction 2025 - Overview",
        "IPL (BCCI)",
        "https://www.iplt20.com/auction/2025",
        "official",
        "text/html",
        "auction_overview_2025.html",
        None,
    ),
    SourceDoc(
        "ipl2025_player_regulations",
        "IPL Governing Council announces TATA IPL Player Regulations 2025-27",
        "IPL (BCCI)",
        "https://www.iplt20.com/news/article/"
        "ipl-governing-council-announces-tata-ipl-player-regulations-2025-27",
        "official",
        "text/html",
        "player_regulations_2025_27.html",
        date(2024, 9, 28),
    ),
    SourceDoc(
        "ipl_teams_page",
        "IPL Teams",
        "IPL (BCCI)",
        "https://www.iplt20.com/teams",
        "official",
        "text/html",
        "teams.html",
        None,
    ),
)
SOURCES_2025_BY_CODE = {s.code: s for s in IPL_2025_SOURCES}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fetch_all(
    cache_dir: Path, force: bool = False, sources: tuple[SourceDoc, ...] = IPL_2026_SOURCES
) -> dict[str, datetime]:
    """Download every source into the cache. Returns retrieval timestamps by code."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    retrieved: dict[str, datetime] = {}
    for src in sources:
        target = cache_dir / src.cache_name
        if target.exists() and not force:
            retrieved[src.code] = datetime.fromtimestamp(target.stat().st_mtime, UTC)
            continue
        request = urllib.request.Request(  # noqa: S310 - fixed https allowlist above
            src.url, headers={"User-Agent": "AuctionGamer-DataImport/1.0"}
        )
        with urllib.request.urlopen(request, timeout=120) as response:  # noqa: S310
            target.write_bytes(response.read())
        retrieved[src.code] = datetime.now(UTC)
    return retrieved
