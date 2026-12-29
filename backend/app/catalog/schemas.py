"""Response schemas for the catalogue API. Money is always integer paise."""

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict


class Page[T](BaseModel):
    items: list[T]
    total: int
    page: int
    page_size: int


class SourceRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    title: str
    publisher: str
    url: str
    published_on: date | None
    retrieved_at: datetime


class FranchiseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    name: str
    city: str | None
    ipl_profile_url: str | None
    official_website: str | None
    logo_asset_ref: str | None
    logo_license_note: str | None
    is_active: bool
    verification_status: str


class FranchiseSeasonOut(BaseModel):
    franchise: FranchiseOut
    season_year: int
    retained_player_count: int
    retained_overseas_count: int
    retained_spend_paise: int | None
    remaining_purse_paise: int | None
    total_purse_paise: int | None
    available_slots: int | None
    available_overseas_slots: int | None
    post_auction_purse_paise: int | None
    post_auction_squad_size: int | None
    post_auction_overseas_count: int | None
    auction_spend_paise: int
    players_bought: int
    verification_status: str
    notes: str | None
    source: SourceRef


class SeasonOut(BaseModel):
    year: int
    competition: str
    name: str
    franchise_count: int
    has_auction: bool
    # Phase 3.1 registry fields. Added without removing anything, so Phase 2 clients still work.
    status: str
    auction_format: str
    format_verification: str
    format_source_url: str | None
    data_status: str
    notes: str | None
    historical_eligible: bool
    simulation_eligible: bool
    availability: str


class PlayerSummary(BaseModel):
    id: uuid.UUID
    full_name: str
    country: str | None
    is_overseas: bool | None
    primary_role: str | None
    is_wicketkeeper: bool | None
    capped_status: str | None
    franchise_code: str | None
    acquisition_type: str | None
    auction_outcome: str | None
    reserve_price_paise: int | None
    final_price_paise: int | None
    verification_status: str


class RosterEntryOut(BaseModel):
    player: PlayerSummary
    acquisition_type: str
    contract_amount_paise: int | None
    is_overseas: bool | None
    effective_from: date
    verification_status: str


class ReleaseOut(BaseModel):
    player_id: uuid.UUID
    full_name: str
    is_overseas: bool | None
    previous_contract_paise: int | None
    verification_status: str


class FranchiseDetailOut(BaseModel):
    franchise: FranchiseOut
    seasons: list[FranchiseSeasonOut]
    roster: list[RosterEntryOut]
    releases: list[ReleaseOut]
    season_year: int | None


class AuctionRecordOut(BaseModel):
    season_year: int
    event_code: str
    auction_type: str
    list_sr_no: int | None
    set_code: str | None
    reserve_price_paise: int
    capped_status: str | None
    previous_team_code: str | None
    outcome: str
    buyer_franchise_code: str | None
    final_price_paise: int | None
    outcome_basis: str
    verification_status: str


class RosterHistoryOut(BaseModel):
    season_year: int
    franchise_code: str
    acquisition_type: str
    contract_amount_paise: int | None
    effective_from: date
    verification_status: str


class ReleaseHistoryOut(BaseModel):
    season_year: int
    franchise_code: str
    previous_contract_paise: int | None


class ConflictOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    season_year: int
    entity_type: str
    entity_key: str
    field: str
    observed: list
    status: str
    chosen_value: str | None
    resolution_note: str


class PlayerDetailOut(BaseModel):
    id: uuid.UUID
    full_name: str
    first_name: str | None
    surname: str | None
    country: str | None
    is_overseas: bool | None
    date_of_birth: date | None
    batting_style: str | None
    bowling_style: str | None
    primary_role: str | None
    secondary_role: str | None
    is_wicketkeeper: bool | None
    state_association: str | None
    ipl_profile_url: str | None
    profile_image_url: str | None
    verification_status: str
    missing_fields: list[str]
    auction_records: list[AuctionRecordOut]
    rosters: list[RosterHistoryOut]
    releases: list[ReleaseHistoryOut]
    conflicts: list[ConflictOut]
    possible_duplicates: list[dict]


class PlayerStatOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    season_year: int
    competition: str
    metric_schema_version: str
    appearances: int | None
    runs: int | None
    balls_faced: int | None
    wickets: int | None
    balls_bowled: int | None
    runs_conceded: int | None
    catches: int | None
    stumpings: int | None
    verification_status: str


class PlayerStatsResponse(BaseModel):
    player_id: uuid.UUID
    items: list[PlayerStatOut]
    status: str
    note: str


class FigureOut(BaseModel):
    scope: str
    metric: str
    value: int
    unit: str
    source_code: str
    source_text: str | None


class AuctionOverviewOut(BaseModel):
    season_year: int
    event_code: str
    auction_type: str
    held_on: date
    venue: str | None
    computed: dict[str, int]
    published: list[FigureOut]
    franchises: list[FranchiseSeasonOut]
    top_buys: list[PlayerSummary]
    conflicts: list[ConflictOut]
    sources: list[SourceRef]


class AuctionResultOut(BaseModel):
    player: PlayerSummary
    list_sr_no: int | None
    set_code: str | None
    outcome: str
    buyer_franchise_code: str | None
    reserve_price_paise: int
    final_price_paise: int | None
    verification_status: str
