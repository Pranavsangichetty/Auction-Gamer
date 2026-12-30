"""Phase 10: production readiness fixes."""

import logging

import pytest
from starlette.websockets import WebSocketDisconnect

from tests.conftest import bearer
from tests.test_auctions import new_user, setup_running, ws_url

pytestmark = pytest.mark.usefixtures("imported_dataset")


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@pytest.fixture
def capture():
    """Capture on the module loggers directly.

    configure_logging() replaces the root handlers, and the test session runs Alembic in-process,
    whose fileConfig disables loggers created before it. Neither happens in a production API.
    """
    handler = _Capture()
    loggers = [logging.getLogger(n) for n in ("app.core.errors", "app.auctions.realtime")]
    for lg in loggers:
        lg.disabled = False
        lg.addHandler(handler)
        lg.setLevel(logging.DEBUG)
    yield handler
    for lg in loggers:
        lg.removeHandler(handler)
        lg.setLevel(logging.NOTSET)


def test_room_code_guesses_are_rate_limited_per_user(client):
    guesser = new_user(client, "guesser10")
    other = new_user(client, "other10")
    statuses = [
        client.post(
            "/api/v1/auctions/rooms/lookup",
            json={"join_code": f"ZZ{i:06d}"},
            headers=bearer(guesser),
        ).status_code
        for i in range(21)
    ]
    assert statuses[:20] == [404] * 20
    assert statuses[20] == 429
    r = client.post(
        "/api/v1/auctions/rooms/lookup", json={"join_code": "ZZ999999"}, headers=bearer(guesser)
    )
    assert r.json()["error"]["code"] == "RATE_LIMITED" and int(r.headers["retry-after"]) > 0
    # Joining with a code counts against the same limit.
    fake = "00000000-0000-0000-0000-000000000000"
    r = client.post(
        f"/api/v1/auctions/{fake}/join",
        json={"join_code": "ZZ000000", "franchise_code": "MI"},
        headers=bearer(guesser),
    )
    assert r.status_code == 429
    # The limit is per user: someone else is unaffected.
    r = client.post(
        "/api/v1/auctions/rooms/lookup", json={"join_code": "ZZ000000"}, headers=bearer(other)
    )
    assert r.status_code == 404


def test_rejected_requests_log_their_code_without_secrets(client, capture):
    token = new_user(client, "logger10")
    r = client.get(
        "/api/v1/auctions/00000000-0000-0000-0000-000000000000/state", headers=bearer(token)
    )
    client.get("/api/v1/auctions", headers={"Authorization": "Bearer not-a-real-token"})
    assert r.status_code == 404
    records = [rec for rec in capture.records if rec.getMessage() == "request rejected"]
    fields = [rec.fields for rec in records]
    assert {"code": "NOT_FOUND", "status": 404, "method": "GET"}.items() <= fields[0].items()
    assert any(f["status"] == 401 for f in fields)
    assert any(rec.levelno == logging.WARNING for rec in records if rec.fields["status"] == 401)
    text = " ".join(str(f) for f in fields)
    assert token not in text and "not-a-real-token" not in text


def test_websocket_lifecycle_is_logged_without_the_ticket(client, capture):
    aid, t = setup_running(client, {"mi": "MI"})
    url = ws_url(client, aid, t["mi"])
    ticket = url.split("ticket=")[1]
    with client.websocket_connect(url) as ws:
        assert ws.receive_json()["type"] == "snapshot"
    with pytest.raises(WebSocketDisconnect), client.websocket_connect(url) as ws:
        ws.receive_json()  # the ticket was single-use
    msgs = [(rec.getMessage(), rec.fields) for rec in capture.records if hasattr(rec, "fields")]
    kinds = [m for m, _ in msgs]
    assert "ws opened" in kinds and "ws closed" in kinds and "ws rejected" in kinds
    rejected = next(f for m, f in msgs if m == "ws rejected")
    assert rejected["close_code"] == 4401 and rejected["auction_id"] == aid
    assert all(ticket not in str(f) for _, f in msgs)
