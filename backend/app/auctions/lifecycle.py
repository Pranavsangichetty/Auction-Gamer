"""Auction state machine. The only place that decides which status changes are legal."""

from app.core.errors import AppError

TRANSITIONS: dict[str, frozenset[str]] = {
    "CREATED": frozenset({"CONFIGURING", "CANCELLED"}),
    "CONFIGURING": frozenset({"READY", "CANCELLED"}),
    "READY": frozenset({"RUNNING", "CANCELLED"}),
    "RUNNING": frozenset({"PLAYER_PRESENTED", "PAUSED", "COMPLETED", "CANCELLED"}),
    "PLAYER_PRESENTED": frozenset({"BIDDING_OPEN", "RUNNING", "PAUSED", "CANCELLED"}),
    "BIDDING_OPEN": frozenset({"SOLD", "UNSOLD", "PAUSED", "CANCELLED"}),
    "SOLD": frozenset({"PLAYER_PRESENTED", "RUNNING", "COMPLETED", "PAUSED", "CANCELLED"}),
    "UNSOLD": frozenset({"PLAYER_PRESENTED", "RUNNING", "COMPLETED", "PAUSED", "CANCELLED"}),
    # PAUSED returns to the status it was paused from (checked in the service).
    "PAUSED": frozenset(
        {"RUNNING", "PLAYER_PRESENTED", "BIDDING_OPEN", "SOLD", "UNSOLD", "CANCELLED"}
    ),
    "COMPLETED": frozenset(),
    "CANCELLED": frozenset(),
}

TERMINAL = frozenset({"COMPLETED", "CANCELLED"})
PRE_LOCK = frozenset({"CREATED", "CONFIGURING"})
LIVE = frozenset({"RUNNING", "PLAYER_PRESENTED", "BIDDING_OPEN", "SOLD", "UNSOLD"})


def can_transition(current: str, target: str) -> bool:
    return target in TRANSITIONS.get(current, frozenset())


def require_transition(current: str, target: str) -> None:
    if not can_transition(current, target):
        raise AppError("INVALID_TRANSITION", f"Auction cannot move from {current} to {target}", 409)
