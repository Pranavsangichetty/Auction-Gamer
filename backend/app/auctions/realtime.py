"""Real-time delivery: WebSocket tickets, the event hub and the server-side lot clock.

The database event log is the source of truth. A connection always sends a snapshot first,
then every event with a higher sequence.

Cross-process delivery: every insert into auction_events fires pg_notify (migration 0005),
which PostgreSQL delivers on commit to every listening process. Each API process runs one
listener thread that wakes its local connections. A fallback poll still guarantees delivery
if a notification is missed (for example while the listener reconnects).

Clock: any number of processes may run clock_loop, but each tick first needs the cluster-wide
advisory lock CLOCK_LOCK_KEY, so exactly one clock closes lots at a time and a standby takes
over if the holder dies. Expiry is judged against database time, not the host clock.

Tickets are single-use: the first connection records the jti in ws_ticket_uses and any reuse
is rejected, in every process.
"""

import asyncio
import json
import logging
import threading
import uuid
from datetime import UTC, datetime, timedelta

import jwt
import psycopg
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import make_url

from app.auctions import service
from app.auctions.models import Auction, AuctionEvent, WsTicketUse
from app.auctions.snapshot import build_snapshot
from app.auth.service import is_family_active
from app.core.clock import utc_now
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import get_session_factory
from app.users.models import User

logger = logging.getLogger(__name__)

TICKET_AUDIENCE = "auction-gamer-ws"
TICKET_TTL_SECONDS = 60
MAX_CLIENT_MESSAGE_BYTES = 2048
MAX_REPLAY_EVENTS = 500
REVALIDATE_SECONDS = 30.0
NOTIFY_CHANNEL = "auction_events"
# Arbitrary fixed 64-bit key for pg_try_advisory_lock; shared by every process and the worker.
CLOCK_LOCK_KEY = 0x4147_434C_4F43_4B31  # "AGCLOCK1"


class EventHub:
    def __init__(self) -> None:
        self._waiters: dict[uuid.UUID, set[asyncio.Event]] = {}
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def subscribe(self, auction_id: uuid.UUID) -> asyncio.Event:
        event = asyncio.Event()
        self._waiters.setdefault(auction_id, set()).add(event)
        return event

    def unsubscribe(self, auction_id: uuid.UUID, event: asyncio.Event) -> None:
        self._waiters.get(auction_id, set()).discard(event)

    def _wake(self, auction_id: uuid.UUID) -> None:
        for event in list(self._waiters.get(auction_id, ())):
            event.set()

    def notify(self, auction_id: uuid.UUID) -> None:
        """Thread-safe: callable from sync request handlers after commit."""
        if self._loop is not None and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._wake, auction_id)


hub = EventHub()


def issue_ticket(
    user_id: uuid.UUID, session_family_id: uuid.UUID, auction_id: uuid.UUID, now: datetime
) -> str:
    s = get_settings()
    payload = {
        "iss": s.jwt_issuer,
        "aud": TICKET_AUDIENCE,
        "sub": str(user_id),
        "sid": str(session_family_id),
        "auc": str(auction_id),
        "typ": "ws",
        "jti": uuid.uuid4().hex,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=TICKET_TTL_SECONDS)).timestamp()),
    }
    return jwt.encode(payload, s.jwt_secret.get_secret_value(), algorithm=s.jwt_algorithm)


def _decode_ticket(ticket: str) -> dict:
    s = get_settings()
    claims = jwt.decode(
        ticket,
        s.jwt_secret.get_secret_value(),
        algorithms=[s.jwt_algorithm],
        audience=TICKET_AUDIENCE,
        issuer=s.jwt_issuer,
        options={"require": ["exp", "sub", "sid", "auc", "typ", "jti"]},
    )
    if claims.get("typ") != "ws":
        raise jwt.InvalidTokenError("wrong ticket type")
    return claims


def consume_ticket(claims: dict) -> None:
    """Record the ticket's jti. A second use, from any process, fails here."""
    with get_session_factory()() as db:
        db.execute(delete(WsTicketUse).where(WsTicketUse.expires_at < func.now()))
        inserted = db.scalar(
            insert(WsTicketUse)
            .values(
                jti=str(claims["jti"])[:64],
                user_id=uuid.UUID(claims["sub"]),
                auction_id=uuid.UUID(claims["auc"]),
                expires_at=datetime.fromtimestamp(int(claims["exp"]), UTC),
            )
            .on_conflict_do_nothing(index_elements=["jti"])
            .returning(WsTicketUse.jti)
        )
        db.commit()
    if inserted is None:
        raise AppError("TICKET_REUSED", "This ticket has already been used", 401)


def _authorise(claims: dict, auction_id: uuid.UUID) -> uuid.UUID:
    """Return the user id if the ticket's user may watch this auction right now."""
    if claims["auc"] != str(auction_id):
        raise AppError("FORBIDDEN", "Ticket is for another auction", 403)
    with get_session_factory()() as db:
        user = db.get(User, uuid.UUID(claims["sub"]))
        if user is None or not user.is_active or user.deleted_at is not None:
            raise AppError("NOT_AUTHENTICATED", "Unknown user", 401)
        if not is_family_active(db, uuid.UUID(claims["sid"]), user.id, utc_now()):
            raise AppError("SESSION_REVOKED", "Session has ended", 401)
        auction = db.get(Auction, auction_id)
        if auction is None:
            raise AppError("NOT_FOUND", "Auction not found", 404)
        service.require_member(db, auction, user)
        return user.id


def _snapshot(auction_id: uuid.UUID, user_id: uuid.UUID) -> dict:
    with get_session_factory()() as db:
        auction = db.get(Auction, auction_id)
        return build_snapshot(db, auction, db.get(User, user_id), utc_now())


def _events_after(auction_id: uuid.UUID, after: int, limit: int) -> list[dict]:
    with get_session_factory()() as db:
        rows = db.scalars(
            select(AuctionEvent)
            .where(AuctionEvent.auction_id == auction_id, AuctionEvent.sequence > after)
            .order_by(AuctionEvent.sequence)
            .limit(limit)
        ).all()
        return [
            {
                "type": "event",
                "sequence": e.sequence,
                "event_type": e.event_type,
                "payload": e.payload,
                "occurred_at": e.created_at.isoformat(),
            }
            for e in rows
        ]


ws_router = APIRouter()


@ws_router.websocket("/auctions/{auction_id}/ws")
async def auction_socket(websocket: WebSocket, auction_id: uuid.UUID, ticket: str = ""):
    origin = websocket.headers.get("origin")
    if origin is not None and origin.rstrip("/") not in get_settings().trusted_origins:
        _ws_log(logging.WARNING, "ws rejected", auction_id, close_code=4403, reason="origin")
        await websocket.close(code=4403)
        return
    try:
        claims = _decode_ticket(ticket)
        user_id = await run_in_threadpool(_authorise, claims, auction_id)
        await run_in_threadpool(consume_ticket, claims)
    except (jwt.InvalidTokenError, AppError, ValueError, KeyError) as err:
        _ws_log(
            logging.WARNING, "ws rejected", auction_id, close_code=4401, reason=type(err).__name__
        )
        await websocket.close(code=4401)
        return

    poll_seconds = get_settings().auction_ws_poll_seconds
    await websocket.accept()
    opened = asyncio.get_running_loop().time()
    close_reason = "client"
    _ws_log(logging.INFO, "ws opened", auction_id, user_id=str(user_id))
    wake = hub.subscribe(auction_id)
    try:
        snap = await run_in_threadpool(_snapshot, auction_id, user_id)
        cursor = snap["auction"]["event_sequence"]
        await websocket.send_json({"type": "snapshot", "sequence": cursor, "state": snap})
        resync: asyncio.Queue[int | None] = asyncio.Queue()

        async def receive() -> None:
            while True:
                raw = await websocket.receive_text()
                if len(raw.encode()) > MAX_CLIENT_MESSAGE_BYTES:
                    await websocket.close(code=1009)
                    return
                try:
                    message = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if message.get("type") == "ping":
                    await websocket.send_json(
                        {"type": "pong", "server_time": datetime.now(UTC).isoformat()}
                    )
                elif message.get("type") == "resync":
                    after = message.get("after")
                    await resync.put(after if isinstance(after, int) and after >= 0 else None)

        receiver = asyncio.create_task(receive())
        last_check = asyncio.get_running_loop().time()
        while not receiver.done():
            try:
                await asyncio.wait_for(wake.wait(), timeout=poll_seconds)
            except TimeoutError:
                pass
            wake.clear()
            while not resync.empty():
                after = resync.get_nowait()
                if after is None or snap["auction"]["event_sequence"] - after > MAX_REPLAY_EVENTS:
                    snap = await run_in_threadpool(_snapshot, auction_id, user_id)
                    cursor = snap["auction"]["event_sequence"]
                    await websocket.send_json(
                        {"type": "snapshot", "sequence": cursor, "state": snap}
                    )
                else:
                    cursor = after
            events = await run_in_threadpool(_events_after, auction_id, cursor, 200)
            for event in events:
                await websocket.send_json(event)
                cursor = event["sequence"]
            now = asyncio.get_running_loop().time()
            if now - last_check > REVALIDATE_SECONDS:
                last_check = now
                await run_in_threadpool(_authorise, claims | {"exp": None}, auction_id)
        await receiver
    except (WebSocketDisconnect, RuntimeError):
        pass
    except AppError:
        close_reason = "access_revoked"
        await websocket.close(code=4401)
    finally:
        hub.unsubscribe(auction_id, wake)
        _ws_log(
            logging.INFO, "ws closed", auction_id, user_id=str(user_id), reason=close_reason,
            seconds=round(asyncio.get_running_loop().time() - opened, 1),
        )  # fmt: skip


def _ws_log(level: int, msg: str, auction_id: uuid.UUID, **fields) -> None:
    """Structured WebSocket lifecycle log. Never includes the ticket."""
    logger.log(level, msg, extra={"fields": {"auction_id": str(auction_id), **fields}})


def _libpq_url() -> str:
    """The SQLAlchemy URL rewritten for a raw psycopg connection."""
    url = make_url(get_settings().database_url.get_secret_value())
    return url.set(drivername="postgresql").render_as_string(hide_password=False)


class ClockLease:
    """Session-level advisory lock held on a dedicated connection.

    PostgreSQL releases it automatically if the connection or process dies, so a standby clock
    acquires it on its next attempt. Only the holder may resolve expired lots.
    """

    def __init__(self, key: int = CLOCK_LOCK_KEY) -> None:
        self.key = key
        self._conn: psycopg.Connection | None = None

    @property
    def held(self) -> bool:
        return self._conn is not None and not self._conn.closed

    def try_acquire(self) -> bool:
        if self.held:
            try:
                self._conn.execute("SELECT 1")  # type: ignore[union-attr]
                return True
            except psycopg.Error:
                self.release()
        conn = psycopg.connect(_libpq_url(), autocommit=True)
        got = conn.execute("SELECT pg_try_advisory_lock(%s)", (self.key,)).fetchone()[0]
        if got:
            self._conn = conn
            return True
        conn.close()
        return False

    def release(self) -> None:
        if self._conn is not None:
            try:
                if not self._conn.closed:
                    self._conn.execute("SELECT pg_advisory_unlock(%s)", (self.key,))
                    self._conn.close()
            except psycopg.Error:
                pass
            self._conn = None


def clock_tick() -> list[uuid.UUID]:
    """One pass of the clock, judged against database time, then one CFAI pass for AI seats."""
    with get_session_factory()() as db:
        now = db.scalar(select(func.clock_timestamp()))
        db.rollback()
        changed = service.resolve_expired(db, now)
        if get_settings().cfai_autobid_enabled:
            from app.cfai.coordinator import run_tick  # imported late: cfai imports service

            now = db.scalar(select(func.clock_timestamp()))
            db.rollback()
            changed += [r.auction_id for r in run_tick(db, now) if r.bid_outcome == "ACCEPTED"]
        return changed


async def clock_loop(
    stop: asyncio.Event, interval: float = 0.25, lease: ClockLease | None = None
) -> None:
    """Close expired lots on the server, independent of any connected browser.

    Waits as a standby until it holds the cluster-wide clock lease.
    """
    lease = lease or ClockLease()
    try:
        while not stop.is_set():
            try:
                if await run_in_threadpool(lease.try_acquire):
                    for auction_id in await run_in_threadpool(clock_tick):
                        hub.notify(auction_id)
            except Exception:
                logger.exception("auction clock tick failed")
                await run_in_threadpool(lease.release)
            try:
                await asyncio.wait_for(stop.wait(), timeout=interval)
            except TimeoutError:
                pass
    finally:
        await run_in_threadpool(lease.release)


class EventListener:
    """LISTEN on the auction_events channel in a background thread and wake local sockets."""

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.connected = threading.Event()

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="auction-listener", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                with psycopg.connect(_libpq_url(), autocommit=True) as conn:
                    conn.execute(f"LISTEN {NOTIFY_CHANNEL}")
                    self.connected.set()
                    while not self._stop.is_set():
                        for note in conn.notifies(timeout=1.0, stop_after=100):
                            try:
                                hub.notify(uuid.UUID(note.payload))
                            except ValueError:
                                continue
            except psycopg.Error:
                self.connected.clear()
                logger.warning("auction listener disconnected; retrying", exc_info=True)
                self._stop.wait(2.0)
        self.connected.clear()
