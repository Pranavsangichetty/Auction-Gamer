"""The six CFAI personalities: configurable variants of the approved CFAI_BASELINE_V1.

Each personality only changes valuation factors. Legal limits (purse, reserve, squad and
overseas caps, increments) are applied by the engine after valuation and by the authoritative
bid validator, so no personality can bid past them. All values are development assumptions,
not official IPL valuations.
"""

from dataclasses import replace
from types import MappingProxyType

from app.cfai.engine import BP, DEFAULT_CONFIG, ROLES, ValuationConfig

STRATEGIC_BUYER = "STRATEGIC_BUYER"
AGGRESSIVE_BIDDER = "AGGRESSIVE_BIDDER"
BOWLING_SPECIALIST = "BOWLING_SPECIALIST"
YOUNG_TALENT_HUNTER = "YOUNG_TALENT_HUNTER"
BALANCED_FRANCHISE = "BALANCED_FRANCHISE"
DATA_DRIVEN_BIDDER = "DATA_DRIVEN_BIDDER"

_B = DEFAULT_CONFIG


def _roles(**overrides: int) -> MappingProxyType:
    return MappingProxyType({r: overrides.get(r, BP) for r in ROLES})


PERSONALITIES: dict[str, ValuationConfig] = {
    # Disciplined: smaller per-player purse share and a weaker premium for needs.
    STRATEGIC_BUYER: replace(
        _B,
        code=STRATEGIC_BUYER,
        role_gap_bp=11_500,
        role_surplus_bp=5_000,
        max_purse_share_bp=2_000,
    ),
    # Competes harder for players it needs, within the same legal limits.
    AGGRESSIVE_BIDDER: replace(
        _B,
        code=AGGRESSIVE_BIDDER,
        role_gap_bp=15_000,
        role_surplus_bp=7_000,
        max_purse_share_bp=4_000,
    ),
    # Bowlers are worth more and the bowling target is larger.
    BOWLING_SPECIALIST: replace(
        _B,
        code=BOWLING_SPECIALIST,
        role_bp=_roles(BOWLER=13_000),
        role_targets=MappingProxyType(
            {"BATTER": 5, "BOWLER": 8, "ALL_ROUNDER": 4, "WICKETKEEPER": 2}
        ),
    ),
    # Uncapped players rate higher; a youth premium applies only when age is recorded.
    YOUNG_TALENT_HUNTER: replace(
        _B,
        code=YOUNG_TALENT_HUNTER,
        capped_bp=MappingProxyType({"CAPPED": 30_000, "UNCAPPED": 20_000, "ASSOCIATE": 12_000}),
        youth_max_age=23,
        youth_bp=12_500,
    ),
    # Wider spread between needed and filled roles keeps the squad even.
    BALANCED_FRANCHISE: replace(
        _B, code=BALANCED_FRANCHISE, role_gap_bp=13_500, role_surplus_bp=5_000
    ),
    # The approved baseline factors over the catalogue attributes, with no stylistic bias.
    DATA_DRIVEN_BIDDER: replace(_B, code=DATA_DRIVEN_BIDDER),
}

# Fixed order used when a seat has no stored profile, so assignment is reproducible.
PERSONALITY_ORDER = (
    STRATEGIC_BUYER,
    AGGRESSIVE_BIDDER,
    BOWLING_SPECIALIST,
    YOUNG_TALENT_HUNTER,
    BALANCED_FRANCHISE,
    DATA_DRIVEN_BIDDER,
)


def personality_for(profile_code: str | None, seat_number: int) -> ValuationConfig | None:
    """The seat's stored personality, else one fixed by seat number. None if the code is unknown."""
    if profile_code is None:
        return PERSONALITIES[PERSONALITY_ORDER[(seat_number - 1) % len(PERSONALITY_ORDER)]]
    return PERSONALITIES.get(profile_code)
