"""Tournament rules (Phase 9C). Every mutation locks the tournament row first.

Fixtures are generated game scheduling, never a real IPL schedule: a deterministic double round
robin by the circle method, so ten franchises play 90 fixtures over 18 rounds and every ordered
pairing happens exactly once. No match is simulated; results are recorded by the host.

Standings are computed on every read from fixtures alone, so they can never drift from the
recorded results.
"""

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auctions import service as auctions
from app.auctions.final_results import build_final_results
from app.auctions.models import Auction
from app.catalog.models import Franchise
from app.core.errors import AppError
from app.tournaments.models import Tournament, TournamentFixture, TournamentFranchise
from app.users.models import User

TEAMS = 10
FORMAT = "DOUBLE_ROUND_ROBIN"
# The game's own points policy, applied to every season. It is not sourced from any IPL
# season's playing conditions and is labelled as such in every response.
SCORING_POLICY = {
    "code": "AUCTION_GAMER_POINTS_V1",
    "status": "GAME_POLICY",
    "win": 2,
    "no_result": 1,
    "loss": 0,
    "ranking": ["points", "won", "net_run_rate", "franchise_code"],
    "net_run_rate": "Only when every decided match of the franchise has both innings recorded",
}

TRANSITIONS = {
    "DRAFT": {"READY", "CANCELLED"},
    "READY": {"IN_PROGRESS", "CANCELLED"},
    "IN_PROGRESS": {"COMPLETED", "CANCELLED"},
    "COMPLETED": set(),
    "CANCELLED": set(),
}


def _not_found() -> AppError:
    return AppError("NOT_FOUND", "Tournament not found", 404)


def _transition(t: Tournament, target: str) -> None:
    if target not in TRANSITIONS[t.status]:
        raise AppError(
            "INVALID_TRANSITION", f"A tournament cannot move from {t.status} to {target}", 409
        )
    t.status = target


def _digest(snapshot: dict) -> str:
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True, default=str).encode()).hexdigest()


def round_robin(codes: list[str]) -> list[tuple[int, str, str]]:
    """Double round robin by the circle method: (round, home, away), deterministic for a list.

    The second half repeats the first with home and away swapped, so each ordered pair meets
    exactly once and each franchise plays every other franchise twice.
    """
    teams = sorted(codes)
    if len(teams) % 2:
        raise ValueError("an even number of franchises is required")
    n = len(teams)
    fixed, rest = teams[0], teams[1:]
    first: list[tuple[int, str, str]] = []
    for r in range(n - 1):
        line = [fixed, *rest]
        for i in range(n // 2):
            a, b = line[i], line[n - 1 - i]
            # Alternate home sides so no franchise is always home or always away.
            first.append((r + 1, a, b) if (r + i) % 2 == 0 else (r + 1, b, a))
        rest = rest[-1:] + rest[:-1]
    second = [(r + n - 1, away, home) for r, home, away in first]
    return first + second


# Creation -------------------------------------------------------------------------------


def _member_auction(db: Session, auction_id: uuid.UUID, user: User) -> Auction:
    auction = db.get(Auction, auction_id)
    if auction is None:
        raise auctions._not_found()
    auctions.require_member(db, auction, user)
    return auction


def create(
    db: Session, auction_id: uuid.UUID, user: User, name: str | None, now: datetime
) -> tuple[Tournament, bool]:
    """Create the auction's tournament, or return the existing one. (tournament, created)."""
    auction = _member_auction(db, auction_id, user)
    auctions.require_host(auction, user)
    existing = db.scalar(select(Tournament).where(Tournament.auction_id == auction.id))
    if existing:
        return existing, False
    if auction.status == "CANCELLED":
        raise AppError("AUCTION_CANCELLED", "A cancelled auction cannot start a tournament", 409)
    if auction.status != "COMPLETED":
        raise AppError(
            "AUCTION_NOT_COMPLETED", "Only a completed auction can start a tournament", 409
        )
    results = build_final_results(db, auction)
    franchises = results["franchises"]
    codes = [f["franchise_code"] for f in franchises]
    if len(franchises) != TEAMS or len(set(codes)) != TEAMS:
        raise AppError(
            "TOURNAMENT_NEEDS_TEN", f"A tournament needs exactly {TEAMS} franchises", 409
        )
    ids = {f.code: f.id for f in db.scalars(select(Franchise).where(Franchise.code.in_(codes)))}
    tournament = Tournament(
        auction_id=auction.id,
        season_year=auction.season_year,
        name=(name or f"{auction.name} League")[:80],
        status="DRAFT",
        format=FORMAT,
        scoring_policy=SCORING_POLICY,
        created_by_user_id=user.id,
        created_at=now,
    )
    db.add(tournament)
    db.flush()
    for f in franchises:
        snapshot = {
            "franchise_code": f["franchise_code"],
            "franchise_name": f["franchise_name"],
            "controller": f["controller"],
            "starting_purse_paise": f["starting_purse_paise"],
            "spent_paise": f["spent_paise"],
            "remaining_purse_paise": f["remaining_purse_paise"],
            "squad_count": f["squad_count"],
            "overseas_count": f["overseas_count"],
            "role_distribution": f["role_distribution"],
            "validation_status": f["validation"]["status"],
            "squad": f["squad"],
        }
        db.add(
            TournamentFranchise(
                tournament_id=tournament.id,
                auction_id=auction.id,
                franchise_id=ids[f["franchise_code"]],
                controller_type=f["controller"]["participant_type"],
                controller_name=f["controller"]["display_name"],
                squad_count=f["squad_count"],
                overseas_count=f["overseas_count"],
                squad_snapshot=snapshot,
                snapshot_sha256=_digest(snapshot),
            )
        )
    try:
        db.flush()
    except IntegrityError:
        # A concurrent request created it first; the unique auction constraint decided.
        db.rollback()
        return db.scalar(select(Tournament).where(Tournament.auction_id == auction_id)), False
    return tournament, True


# Lifecycle ------------------------------------------------------------------------------


def _locked(db: Session, tournament_id: uuid.UUID, user: User, host: bool) -> Tournament:
    t = db.scalar(select(Tournament).where(Tournament.id == tournament_id).with_for_update())
    if t is None:
        raise _not_found()
    auction = db.get(Auction, t.auction_id)
    try:
        auctions.require_member(db, auction, user)
    except AppError as err:
        raise _not_found() from err
    if host:
        auctions.require_host(auction, user)
    return t


def make_ready(db: Session, tournament_id: uuid.UUID, user: User, now: datetime) -> Tournament:
    """Freeze the entrants and generate the fixtures, once."""
    t = _locked(db, tournament_id, user, host=True)
    _transition(t, "READY")
    teams = db.execute(
        select(TournamentFranchise.franchise_id, Franchise.code)
        .join(Franchise, Franchise.id == TournamentFranchise.franchise_id)
        .where(TournamentFranchise.tournament_id == t.id)
    ).all()
    by_code = {code: fid for fid, code in teams}
    for number, (rnd, home, away) in enumerate(round_robin(list(by_code)), start=1):
        db.add(
            TournamentFixture(
                tournament_id=t.id,
                fixture_number=number,
                round=rnd,
                home_franchise_id=by_code[home],
                away_franchise_id=by_code[away],
                status="SCHEDULED",
            )
        )
    t.ready_at = now
    return t


def start(db: Session, tournament_id: uuid.UUID, user: User, now: datetime) -> Tournament:
    t = _locked(db, tournament_id, user, host=True)
    _transition(t, "IN_PROGRESS")
    t.started_at = now
    return t


def complete(db: Session, tournament_id: uuid.UUID, user: User, now: datetime) -> Tournament:
    t = _locked(db, tournament_id, user, host=True)
    pending = db.scalar(
        select(TournamentFixture.id)
        .where(TournamentFixture.tournament_id == t.id, TournamentFixture.status == "SCHEDULED")
        .limit(1)
    )
    if t.status == "IN_PROGRESS" and pending:
        raise AppError("FIXTURES_PENDING", "Every fixture needs a result first", 409)
    _transition(t, "COMPLETED")
    t.ended_at = now
    return t


def cancel(db: Session, tournament_id: uuid.UUID, user: User, now: datetime) -> Tournament:
    t = _locked(db, tournament_id, user, host=True)
    _transition(t, "CANCELLED")
    t.ended_at = now
    return t


# Results --------------------------------------------------------------------------------


@dataclass(frozen=True)
class ResultInput:
    outcome: str  # WIN, NO_RESULT or CANCELLED
    winner_code: str | None
    home_runs: int | None
    home_balls: int | None
    away_runs: int | None
    away_balls: int | None
    summary: str | None


def record_result(
    db: Session,
    tournament_id: uuid.UUID,
    fixture_id: uuid.UUID,
    user: User,
    body: ResultInput,
    now: datetime,
) -> tuple[TournamentFixture, bool]:
    """Record one fixture's result. Repeating the identical result is a no-op. (fixture, new)."""
    t = _locked(db, tournament_id, user, host=True)
    fixture = db.scalar(
        select(TournamentFixture)
        .where(TournamentFixture.id == fixture_id, TournamentFixture.tournament_id == t.id)
        .with_for_update()
    )
    if fixture is None:
        raise AppError("NOT_FOUND", "Fixture not found", 404)
    codes = {f.id: f.code for f in db.scalars(select(Franchise))}
    home, away = codes[fixture.home_franchise_id], codes[fixture.away_franchise_id]
    status = {"WIN": "COMPLETED", "NO_RESULT": "NO_RESULT", "CANCELLED": "CANCELLED"}[body.outcome]
    winner = None
    if body.outcome == "WIN":
        if body.winner_code not in (home, away):
            raise AppError("INVALID_RESULT", f"The winner must be {home} or {away}", 422)
        winner = (
            fixture.home_franchise_id if body.winner_code == home else fixture.away_franchise_id
        )
    elif body.winner_code is not None:
        raise AppError("INVALID_RESULT", "Only a win names a winner", 422)
    scores = (body.home_runs, body.home_balls, body.away_runs, body.away_balls)
    if any(s is not None for s in scores):
        if any(s is None for s in scores):
            raise AppError("INVALID_RESULT", "Record both innings in full or neither", 422)
        if body.outcome == "CANCELLED":
            raise AppError("INVALID_RESULT", "A cancelled fixture has no scores", 422)
        if body.outcome == "WIN":
            mine = body.home_runs if body.winner_code == home else body.away_runs
            theirs = body.away_runs if body.winner_code == home else body.home_runs
            if mine <= theirs:
                raise AppError("INVALID_RESULT", "The winner must have scored more runs", 422)
    if fixture.status != "SCHEDULED":
        same = (
            fixture.status == status
            and fixture.winner_franchise_id == winner
            and (fixture.home_runs, fixture.home_balls, fixture.away_runs, fixture.away_balls)
            == scores
        )
        if same:
            return fixture, False
        raise AppError("FIXTURE_DECIDED", "This fixture already has a different result", 409)
    if t.status != "IN_PROGRESS":
        raise AppError("TOURNAMENT_NOT_IN_PROGRESS", "Results are recorded while in progress", 409)
    fixture.status = status
    fixture.winner_franchise_id = winner
    fixture.home_runs, fixture.home_balls, fixture.away_runs, fixture.away_balls = scores
    fixture.result_summary = (body.summary or "").strip()[:200] or None
    fixture.recorded_by_user_id, fixture.recorded_at = user.id, now
    return fixture, True


# Reads ----------------------------------------------------------------------------------


def standings(fixtures: list[dict], codes: list[str], policy: dict = SCORING_POLICY) -> list[dict]:
    """Table from fixture dicts. Only COMPLETED and NO_RESULT fixtures count."""
    rows = {
        c: {"franchise_code": c, "played": 0, "won": 0, "lost": 0, "no_result": 0, "points": 0}
        for c in codes
    }
    runs = {c: {"for": 0, "faced": 0, "against": 0, "bowled": 0, "complete": True} for c in codes}
    for f in fixtures:
        if f["status"] not in ("COMPLETED", "NO_RESULT"):
            continue
        home, away = f["home_code"], f["away_code"]
        for side in (home, away):
            rows[side]["played"] += 1
        if f["status"] == "NO_RESULT":
            for side in (home, away):
                rows[side]["no_result"] += 1
                rows[side]["points"] += policy["no_result"]
            continue
        loser = away if f["winner_code"] == home else home
        rows[f["winner_code"]]["won"] += 1
        rows[f["winner_code"]]["points"] += policy["win"]
        rows[loser]["lost"] += 1
        rows[loser]["points"] += policy["loss"]
        s = f["score"]
        for side, other in ((home, "away"), (away, "home")):
            mine = "home" if side == home else "away"
            if s is None:
                runs[side]["complete"] = False
                continue
            runs[side]["for"] += s[f"{mine}_runs"]
            runs[side]["faced"] += s[f"{mine}_balls"]
            runs[side]["against"] += s[f"{other}_runs"]
            runs[side]["bowled"] += s[f"{other}_balls"]
    out = []
    for c, row in rows.items():
        r = runs[c]
        decided = row["won"] + row["lost"]
        nrr = None
        if decided and r["complete"]:
            nrr = round(r["for"] / (r["faced"] / 6) - r["against"] / (r["bowled"] / 6), 3)
        out.append(row | {"net_run_rate": nrr})
    out.sort(
        key=lambda x: (
            -x["points"],
            -x["won"],
            -(x["net_run_rate"] if x["net_run_rate"] is not None else float("-inf")),
            x["franchise_code"],
        )
    )
    for i, row in enumerate(out, start=1):
        row["position"] = i
    return out


def _fixture_json(f: TournamentFixture, codes: dict) -> dict:
    score = None
    if f.home_runs is not None:
        score = {
            "home_runs": f.home_runs,
            "home_balls": f.home_balls,
            "away_runs": f.away_runs,
            "away_balls": f.away_balls,
        }
    return {
        "id": str(f.id),
        "fixture_number": f.fixture_number,
        "round": f.round,
        "home_code": codes[f.home_franchise_id],
        "away_code": codes[f.away_franchise_id],
        "status": f.status,
        "scheduled_at": f.scheduled_at,
        "winner_code": codes.get(f.winner_franchise_id),
        "score": score,
        "result_summary": f.result_summary,
        "recorded_at": f.recorded_at,
    }


def detail(db: Session, t: Tournament, viewer: User) -> dict:
    auction = db.get(Auction, t.auction_id)
    codes = {f.id: f.code for f in db.scalars(select(Franchise))}
    entrants = db.scalars(
        select(TournamentFranchise).where(TournamentFranchise.tournament_id == t.id)
    ).all()
    fixtures = [
        _fixture_json(f, codes)
        for f in db.scalars(
            select(TournamentFixture)
            .where(TournamentFixture.tournament_id == t.id)
            .order_by(TournamentFixture.fixture_number)
        )
    ]
    mine = auctions.participant_for_user(db, auction.id, viewer.id)
    counts = {s: 0 for s in ("SCHEDULED", "COMPLETED", "NO_RESULT", "CANCELLED")}
    for f in fixtures:
        counts[f["status"]] += 1
    return {
        "tournament": {
            "id": str(t.id),
            "auction_id": str(t.auction_id),
            "name": t.name,
            "season_year": t.season_year,
            "room_mode": auction.mode,
            "status": t.status,
            "format": t.format,
            # Fixtures are generated by the game, never a real IPL schedule or result.
            "schedule_type": "GENERATED",
            "scoring_policy": t.scoring_policy,
            "created_at": t.created_at,
            "ready_at": t.ready_at,
            "started_at": t.started_at,
            "ended_at": t.ended_at,
            "is_host": auction.host_user_id == viewer.id or auctions.is_admin(viewer),
            "your_franchise_code": codes.get(mine.franchise_id) if mine else None,
            "fixture_counts": counts,
        },
        "franchises": sorted(
            (
                {
                    "franchise_code": codes[e.franchise_id],
                    "controller_type": e.controller_type,
                    "controller_name": e.controller_name,
                    "squad_count": e.squad_count,
                    "overseas_count": e.overseas_count,
                    "snapshot_sha256": e.snapshot_sha256,
                    "squad_snapshot": e.squad_snapshot,
                }
                for e in entrants
            ),
            key=lambda x: x["franchise_code"],
        ),
        "fixtures": fixtures,
        "standings": standings(
            fixtures, sorted(codes[e.franchise_id] for e in entrants), t.scoring_policy
        ),
    }


def get_for_member(db: Session, tournament_id: uuid.UUID, user: User) -> Tournament:
    t = db.get(Tournament, tournament_id)
    if t is None:
        raise _not_found()
    try:
        auctions.require_member(db, db.get(Auction, t.auction_id), user)
    except AppError as err:
        raise _not_found() from err
    return t


def for_auction(db: Session, auction_id: uuid.UUID, user: User) -> Tournament:
    auction = _member_auction(db, auction_id, user)
    t = db.scalar(select(Tournament).where(Tournament.auction_id == auction.id))
    if t is None:
        raise AppError("TOURNAMENT_NOT_FOUND", "This auction has no tournament yet", 404)
    return t
