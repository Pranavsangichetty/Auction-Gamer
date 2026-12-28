"""Real-time delivery: WebSocket tickets, the event hub and the server-side lot clock.

The database event log is the source of truth. A connection always sends a snapshot first,
then every event with a higher sequence. The hub only wakes connections early; a one-second
poll guarantees delivery even for events written by another process or after a missed wake-up.
"""

import asyncio
import json
import logging
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select

from app.auctions import service
from app.auctions.models import Auction, AuctionEvent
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
POLL_SECONDS = 1.0
REVALIDATE_SECONDS = 30.0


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
        options={"require": ["exp", "sub", "sid", "auc", "typ"]},
    )
    if claims.get("typ") != "ws":
        raise jwt.InvalidTokenError("wrong ticket type")
    return claims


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
        await websocket.close(code=4403)
        return
    try:
        claims = _decode_ticket(ticket)
        user_id = await run_in_threadpool(_authorise, claims, auction_id)
    except (jwt.InvalidTokenError, AppError, ValueError, KeyError):
        await websocket.close(code=4401)
        return

    await websocket.accept()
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
                await asyncio.wait_for(wake.wait(), timeout=POLL_SECONDS)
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
        await websocket.close(code=4401)
    finally:
        hub.unsubscribe(auction_id, wake)


async def clock_loop(stop: asyncio.Event, interval: float = 0.25) -> None:
    """Close expired lots on the server, independent of any connected browser."""

    def tick() -> list[uuid.UUID]:
        with get_session_factory()() as db:
            return service.resolve_expired(db, utc_now())

    while not stop.is_set():
        try:
            for auction_id in await run_in_threadpool(tick):
                hub.notify(auction_id)
        except Exception:
            logger.exception("auction clock tick failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except TimeoutError:
            pass
