"""Phase 3.2 realtime hardening tests against PostgreSQL 16.

Covers single-use WebSocket tickets, the clock advisory lease, commit-time pg_notify and a real
two-process run: two Uvicorn servers on the test database with both clocks enabled.
"""

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import psycopg
import pytest
import websockets
from sqlalchemy import func, select, text
from starlette.websockets import WebSocketDisconnect

from app.auctions.models import AuctionEvent, AuctionResult, WsTicketUse
from app.auctions.realtime import NOTIFY_CHANNEL, ClockLease, _libpq_url
from tests.conftest import ORIGIN_HEADERS, STRONG_PASSWORD, bearer
from tests.test_auctions import setup_running, ws_url

pytestmark = pytest.mark.usefixtures("imported_dataset")

BACKEND = Path(__file__).resolve().parents[1]
PRESET = "IPL_2026_SIM_ASSUMPTIONS_V1"


# Single-use tickets ----------------------------------------------------------------------------


def test_ticket_opens_exactly_one_connection(client, db):
    aid, t = setup_running(client, {"mi": "MI"})
    url = ws_url(client, aid, t["mi"])
    with client.websocket_connect(url) as ws:
        assert ws.receive_json()["type"] == "snapshot"
    with pytest.raises(WebSocketDisconnect) as exc, client.websocket_connect(url) as ws:
        ws.receive_json()
    assert exc.value.code == 4401
    assert db.scalar(select(func.count()).select_from(WsTicketUse)) == 1
    # A fresh ticket still works.
    with client.websocket_connect(ws_url(client, aid, t["mi"])) as ws:
        assert ws.receive_json()["type"] == "snapshot"


def test_rejected_ticket_is_not_consumed(client, db):
    aid, t = setup_running(client, {"mi": "MI"})
    other = setup_running_second(client)
    url = ws_url(client, aid, t["mi"]).replace(aid, other)
    with pytest.raises(WebSocketDisconnect), client.websocket_connect(url) as ws:
        ws.receive_json()
    assert db.scalar(select(func.count()).select_from(WsTicketUse)) == 0


def setup_running_second(client) -> str:
    from tests.test_auctions import setup_second_auction

    return setup_second_auction(client)


def test_expired_ticket_rows_are_purged(client, db):
    aid, t = setup_running(client, {"mi": "MI"})
    user_id = db.scalar(text("SELECT id FROM users WHERE email = 'mi@example.com'"))
    db.add(
        WsTicketUse(
            jti="stale",
            user_id=user_id,
            auction_id=uuid.UUID(aid),
            expires_at=datetime.now(UTC) - timedelta(minutes=5),
        )
    )
    db.commit()
    with client.websocket_connect(ws_url(client, aid, t["mi"])) as ws:
        ws.receive_json()
    db.expire_all()
    assert db.get(WsTicketUse, "stale") is None
    assert db.scalar(select(func.count()).select_from(WsTicketUse)) == 1


# Clock lease -----------------------------------------------------------------------------------


def test_clock_lease_is_exclusive_and_fails_over():
    key = 0x7E57_0000_0000_0001  # test-only key, never the production one
    a, b = ClockLease(key), ClockLease(key)
    try:
        assert a.try_acquire() is True
        assert a.try_acquire() is True  # re-entrant for the holder
        assert b.try_acquire() is False
        a._conn.close()  # simulate the holder dying: PostgreSQL drops its lock
        time.sleep(0.2)
        assert b.try_acquire() is True
        assert a.try_acquire() is False
    finally:
        a.release()
        b.release()


# Commit-time notification ----------------------------------------------------------------------


def test_events_notify_only_on_commit(client):
    with psycopg.connect(_libpq_url(), autocommit=True) as listener:
        listener.execute(f"LISTEN {NOTIFY_CHANNEL}")
        token = client.post(
            "/api/v1/auth/register",
            json={
                "email": "n@example.com",
                "password": STRONG_PASSWORD,
                "display_name": "Notify Owner",
            },
            headers=ORIGIN_HEADERS,
        ).json()["access_token"]
        r = client.post(
            "/api/v1/auctions",
            json={"name": "Notify", "assumption_preset": PRESET},
            headers=bearer(token),
        )
        aid = r.json()["auction"]["id"]
        committed = [n.payload for n in listener.notifies(timeout=2.0, stop_after=1)]
        # A real event insert that is rolled back must not notify anyone.
        with psycopg.connect(_libpq_url()) as writer:
            writer.execute(
                "INSERT INTO auction_events (id, auction_id, sequence, event_type, payload, "
                "created_at) VALUES (gen_random_uuid(), %s, 9999, 'test.rolled_back', '{}', now())",
                (aid,),
            )
            writer.rollback()
        rolled_back = [n.payload for n in listener.notifies(timeout=1.0, stop_after=1)]
    assert committed == [aid]
    assert rolled_back == []


# Two real processes ----------------------------------------------------------------------------


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _start_server(port: int, log) -> subprocess.Popen:
    env = dict(os.environ)
    env.update(
        {
            "AUCTION_CLOCK_ENABLED": "true",
            "AUCTION_CLOCK_INTERVAL_SECONDS": "0.1",
            "AUCTION_REALTIME_LISTEN": "true",
            # A long fallback poll proves delivery comes from LISTEN/NOTIFY, not polling.
            "AUCTION_WS_POLL_SECONDS": "30",
            # This test drives every bid itself; CFAI bidding is covered in test_cfai_coordinator.
            "CFAI_AUTOBID_ENABLED": "false",
            "ALLOWED_HOSTS": "127.0.0.1,localhost",
            "LOG_LEVEL": "INFO",
        }
    )
    # Fixed argument list (this interpreter running uvicorn on a local port): no untrusted input.
    return subprocess.Popen(  # noqa: S603
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=BACKEND,
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )


def _wait_ready(base: str) -> None:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            if httpx.get(f"{base}/api/v1/health", timeout=2).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.3)
    raise RuntimeError(f"server at {base} did not start")


@pytest.fixture
def two_servers(tmp_path):
    ports = [_free_port(), _free_port()]
    logs = [open(tmp_path / f"server_{p}.log", "wb") for p in ports]  # noqa: SIM115
    procs = [_start_server(p, log) for p, log in zip(ports, logs, strict=True)]
    try:
        bases = [f"http://127.0.0.1:{p}" for p in ports]
        for b in bases:
            _wait_ready(b)
        yield bases
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            try:
                p.wait(timeout=15)
            except subprocess.TimeoutExpired:
                p.kill()
        for log in logs:
            log.close()
        for p in ports:
            print(f"--- server {p} log ---")
            print((tmp_path / f"server_{p}.log").read_text(errors="replace")[-4000:])


def _register(api: httpx.Client, name: str) -> str:
    r = api.post(
        "/api/v1/auth/register",
        json={"email": f"{name}@example.com", "password": STRONG_PASSWORD, "display_name": name},
        headers=ORIGIN_HEADERS,
    )
    assert r.status_code == 201, r.text
    return r.json()["access_token"]


def test_two_processes_share_events_and_one_clock(two_servers, db):
    base_a, base_b = two_servers
    a, b = httpx.Client(base_url=base_a, timeout=30), httpx.Client(base_url=base_b, timeout=30)
    host, mi = _register(a, "host"), _register(a, "mi")
    state = a.post(
        "/api/v1/auctions",
        json={
            "name": "Two process",
            "assumption_preset": PRESET,
            "rule_overrides": {"lot_open_seconds": 3, "bid_reset_seconds": 3},
            "host_franchise_code": "CSK",
        },
        headers=bearer(host),
    ).json()
    aid, code = state["auction"]["id"], state["join_code"]
    assert (
        a.post(
            f"/api/v1/auctions/{aid}/join",
            json={"join_code": code, "franchise_code": "MI"},
            headers=bearer(mi),
        ).status_code
        == 201
    )
    for step in ("participants/fill-ai", "lock", "start"):
        assert a.post(f"/api/v1/auctions/{aid}/{step}", headers=bearer(host)).status_code == 200
    lot = a.post(f"/api/v1/auctions/{aid}/lots/present", headers=bearer(host)).json()["current_lot"]
    lot = a.post(f"/api/v1/auctions/{aid}/lots/{lot['lot_id']}/open", headers=bearer(host)).json()[
        "current_lot"
    ]
    ticket = b.post(f"/api/v1/auctions/{aid}/ws-ticket", headers=bearer(mi)).json()["ticket"]
    ws_b = f"ws://{base_b.removeprefix('http://')}/api/v1/auctions/{aid}/ws?ticket={ticket}"
    ws_a = f"ws://{base_a.removeprefix('http://')}/api/v1/auctions/{aid}/ws?ticket={ticket}"

    async def scenario() -> dict:
        out = {}
        async with websockets.connect(ws_b, origin="http://localhost:3000") as sock:
            snap = json.loads(await sock.recv())
            assert snap["type"] == "snapshot"
            # The bid is written by process A; process B's socket must hear it via NOTIFY.
            sent = time.monotonic()
            r = await asyncio.to_thread(
                a.post,
                f"/api/v1/auctions/{aid}/lots/{lot['lot_id']}/bids",
                json={
                    "amount_paise": lot["next_bid_paise"],
                    "expected_lot_version": lot["version"],
                    "idempotency_key": uuid.uuid4().hex,
                },
                headers=bearer(mi),
            )
            assert r.status_code in (200, 201), r.text
            while True:
                msg = json.loads(await asyncio.wait_for(sock.recv(), timeout=10))
                if msg.get("event_type") == "bid.accepted":
                    out["bid_latency"] = time.monotonic() - sent
                    break
            # Both processes run a clock; the lot must close exactly once.
            while True:
                msg = json.loads(await asyncio.wait_for(sock.recv(), timeout=20))
                if msg.get("event_type") in ("lot.sold", "lot.unsold"):
                    out["closed_by"] = msg["event_type"]
                    break
        # The same ticket cannot be reused on the other process. A real server refuses the
        # handshake (HTTP 403) because the socket is closed before it is accepted.
        try:
            async with websockets.connect(ws_a, origin="http://localhost:3000") as sock:
                await sock.recv()
            out["reuse"] = "accepted"
        except websockets.InvalidStatus as exc:
            out["reuse"] = exc.response.status_code
        except websockets.ConnectionClosed as exc:
            out["reuse"] = exc.rcvd.code if exc.rcvd else None
        return out

    out = asyncio.run(scenario())
    assert out["bid_latency"] < 5, out  # fallback poll is 30 s
    assert out["closed_by"] == "lot.sold"
    assert out["reuse"] in (403, 4401), out
    time.sleep(1.5)  # give any second clock a chance to (wrongly) act
    db.expire_all()
    lot_id = uuid.UUID(lot["lot_id"])
    assert db.scalar(select(func.count()).where(AuctionResult.lot_id == lot_id)) == 1
    sold = db.scalar(
        select(func.count()).where(
            AuctionEvent.auction_id == uuid.UUID(aid), AuctionEvent.event_type == "lot.sold"
        )
    )
    assert sold == 1
