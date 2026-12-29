# PostgreSQL Database Design

Use PostgreSQL with SQLAlchemy 2 typed declarative mappings and Alembic.

## Money representation (approved in Phase 0.1)

- Every internal INR amount is a **64-bit integer of whole paise**: PostgreSQL `BIGINT`, Python `int`, TypeScript `number` only after a safe-integer check or `bigint`. Column and JSON field names end in `_paise`.
- ₹1 = 100 paise. ₹1 lakh = 10,000,000 paise. ₹1 crore = 1,000,000,000 paise. The largest 2026 purse (₹125 crore) is 125,000,000,000 paise, which exceeds 32-bit range, so `INTEGER` is forbidden for money.
- Arithmetic is integer addition, subtraction and comparison only. No division or percentage is applied to authoritative money. Any derived ratio (for example CFAI valuation) is non-authoritative and is rounded down to a legal bid step before it becomes a bid.
- Never use `float`, `REAL`, `DOUBLE PRECISION` or JavaScript floating arithmetic on money.
- Import boundary: parse source text with `Decimal`, multiply by the exact unit factor and reject any value with a fractional paise remainder.
- Display boundary: format from paise. Amounts of ₹1 crore or more show in crore (for example ₹2 crore, ₹25.2 crore, ₹2.75 crore) and smaller amounts show in lakh (for example ₹30 lakh, ₹75 lakh). Trailing zero decimals are trimmed. Formatting never feeds back into stored values.
- All money columns carry `CHECK (column >= 0)` unless a negative value is explicitly meaningful.

## Implementation status

| Migration | Phase | Tables |
|---|---|---|
| `0001_initial_auth` | 1 | `users`, `auth_sessions` |
| `0002_catalog_history` | 2 | `data_sources`, `dataset_versions`, `import_runs`, `published_figures`, `source_conflicts`, `seasons`, `franchises`, `franchise_seasons`, `players`, `player_source_keys`, `player_identity_flags`, `historical_auction_events`, `player_auction_records`, `franchise_season_rosters`, `player_releases`, `player_season_stats`; adds `users.role` |
| `0003_auction_engine` | 3 | `auction_rulesets`, `auctions`, `auction_participants`, `auction_franchise_balances`, `auction_squad_entries`, `auction_lots`, `auction_bids` (immutable by trigger), `auction_bid_rejections`, `auction_results`, `auction_events` |
| `0004_multi_season` | 3.1 | No new tables. Adds registry columns to `seasons` and seeds 2022 to 2027; adds `verification_status` and `historical_eligible` to `auction_rulesets`; adds `season_year` to `auction_participants` and `auction_franchise_balances` and `historical_event_id` to `auction_lots` (all backfilled); adds the composite keys listed below |
| `0005_realtime_hardening` | 3.2 | `ws_ticket_uses` (one row per consumed WebSocket ticket `jti`); trigger `auction_events_notify` on `auction_events` that calls `pg_notify('auction_events', auction_id)` on insert |

Phase 3.2 data: IPL 2025 is imported from official sources into the same tables as 2026 (`historical_auction_events` code `IPL_2025_MEGA`, 577 `player_auction_records`, 10 `franchise_seasons`, 182 auction roster rows). No retained-player roster rows exist for 2025 because the reviewed official sources do not name them; the open conflict `2025:all retained_player_names` records the gap.

Phase 3.1 season isolation. The conceptual season entities map onto existing tables:

| Concept | Table |
|---|---|
| Season | `seasons` (year is the key; status, format, format verification, data status, notes) |
| Season ruleset | `auction_rulesets` plus the code registry in `app/auctions/rules.py` |
| Season franchise | `franchise_seasons` (a row means the franchise took part in that season) |
| Season player | `player_auction_records` of the season's `historical_auction_events` row |
| Season auction data | `auctions` and its child tables, now tied to one season by composite keys |

Composite foreign keys make cross-season rows impossible at the database level:
- `auctions (ruleset_id, season_year)` and `(historical_event_id, season_year)` must match the ruleset and the event.
- `auction_participants` and `auction_franchise_balances` carry the auction's `season_year` and must name a `franchise_seasons` row of that season.
- `auction_lots (player_auction_record_id, historical_event_id, player_id)` must be a record of the auction's own event and player.
- Bids, results and squad entries must agree with their lot `(id, auction_id, player_id)` and with a seated participant `(auction_id, franchise_id)`. A result's winning bid must belong to the same lot.

Phase 3 notes: the live auction tables reuse `franchises`, `players`, `seasons`, `franchise_seasons` and `player_auction_records` by foreign key. The design name `franchise_purses` is implemented as `auction_franchise_balances`, `squad_players` as `auction_squad_entries`, and `auction_history` plus `outbox_events` are merged into `auction_events` (the ordered log that WebSockets deliver). Idempotency keys live on `auction_bids` and `auction_bid_rejections` rather than in a separate table.

Phase 2 differences from the design above, all deliberate:
- `player_auction_records` also stores registration fields (`list_sr_no`, `set_code`, `capped_status`, `previous_team_code`, reserve price) so one row covers eligibility, participation and outcome for a player in one auction. `outcome_basis` records whether an outcome came from an official sold record or was inferred.
- Roster exclusivity uses a partial unique index (`player_id, season_year` where `effective_to IS NULL`) instead of a `btree_gist` exclusion constraint, so no database extension is needed.
- `player_source_keys` maps each source row to a player, which makes imports idempotent without relying on names.
- `player_identity_flags` stores possible duplicates for review; nothing is merged automatically.
- `published_figures` stores aggregate figures exactly as published so they can be compared with computed values.
- Season identity uses the season year (`seasons.year`) as its primary key.
- Capped status is season-specific and lives on the auction record, not the canonical player.

## Core entities

| Table | Purpose / key relationships |
|---|---|
| `users` | Account identity; unique normalized email/username |
| `auth_sessions` | User sessions, hashed refresh-token family, expiry, rotation and revocation |
| `franchises` | Exactly 10 canonical franchise records per rules/data version |
| `players` | Canonical identity, nationality, role classification and source references |
| `player_season_stats` | One player + season + competition + stat schema version |
| `historical_auction_events` | One real-world auction (season, `MINI` or `MEGA`, date and source) |
| `player_auction_records` | Historical outcome of one player in one real auction event: reserve price, status, buyer and price |
| `franchise_season_rosters` | Season-specific player ownership: retained, traded, auction-acquired or released, with effective dates |
| `data_sources` | Source URL, publisher, retrieval time, verification status and license/terms notes |
| `dataset_versions` | Immutable import version, checksum, importer and review status |
| `auction_rulesets` | Versioned rules and parameters, effective date and source references |
| `auctions` | Live or simulated auction aggregate: mode, status, seed, room, ruleset and dataset version |
| `auction_configurations` | Bid increment, lot clock, extension policy and simulation settings |
| `auction_participants` | Auction seat, user or AI profile, franchise and ready status |
| `franchise_purses` | Auction + franchise, starting purse, spent and remaining |
| `squad_players` | Auction + franchise + player, acquisition type, price and roster state |
| `auction_lots` | Ordered player lots, status, current price, leader and deadline |
| `bids` | Append-only bid attempts accepted into the auction ledger |
| `auction_results` | Final sold/unsold result per lot with winning bid and reason |
| `ai_profiles` | Personality configuration and strategy version |
| `ai_decision_logs` | Feature snapshot reference, candidate action, chosen action, reason codes and seed |
| `auction_history` | Append-only domain events / replay records |
| `multiplayer_rooms` | Room lifecycle, owner, capacity fixed at 10 and settings |
| `room_participants` | User/AI seat assignment, unique seat and franchise |
| `notifications` | User/room notification, delivery state and timestamps |
| `simulation_runs` | Experiment definition, seed range, engine version and status |
| `simulation_metrics` | Per-run/per-franchise metric aggregates |
| `outbox_events` | Transactional event publication queue |
| `idempotency_keys` | Scope, key, request hash and stored response reference |

## Historical auction and roster tables

These tables hold **imported historical facts**. They are read-only to gameplay and are never written by a live or simulated auction. Live results go to `auction_results` and `squad_players`.

### `historical_auction_events`

One row per real-world auction (for example the 16 December 2025 IPL 2026 auction).

| Column | Type | Rules |
|---|---|---|
| `id` | UUID | PK |
| `code` | TEXT | Unique, for example `IPL_2026_MINI` |
| `season` | SMALLINT | Season the auction is for |
| `auction_type` | ENUM `MINI`, `MEGA` | Required. Prevents mixing rule profiles |
| `held_on` | DATE | Required |
| `venue` | TEXT | Nullable |
| `source_id` | UUID | FK `data_sources`, required |
| `dataset_version_id` | UUID | FK `dataset_versions`, required |

Unique `(season, auction_type, held_on)`.

### `player_auction_records`

| Column | Type | Rules |
|---|---|---|
| `id` | UUID | PK |
| `historical_auction_event_id` | UUID | FK `historical_auction_events`, `ON DELETE RESTRICT` |
| `player_id` | UUID | FK `players`, `ON DELETE RESTRICT` |
| `reserve_price_paise` | BIGINT | Required, `> 0` |
| `player_category` | ENUM `CAPPED_INDIAN`, `UNCAPPED_INDIAN`, `CAPPED_OVERSEAS`, `UNCAPPED_OVERSEAS` | As listed in the official auction list |
| `outcome` | ENUM `SOLD`, `UNSOLD`, `WITHDRAWN`, `NOT_PRESENTED` | Required |
| `buyer_franchise_id` | UUID | FK `franchises`, nullable |
| `final_price_paise` | BIGINT | Nullable |
| `auction_round` | ENUM `MAIN`, `ACCELERATED` | Nullable when unknown |
| `source_id` | UUID | FK `data_sources`, required |
| `dataset_version_id` | UUID | FK `dataset_versions`, required |
| `verification_status` | ENUM `verified`, `unverified`, `conflicting`, `missing` | Required |
| `source_text` | TEXT | Raw value as published |

Constraints:
- Unique `(historical_auction_event_id, player_id, dataset_version_id)`: one outcome per player per auction per dataset version.
- `CHECK (outcome <> 'SOLD' OR (buyer_franchise_id IS NOT NULL AND final_price_paise IS NOT NULL))`.
- `CHECK (outcome = 'SOLD' OR (buyer_franchise_id IS NULL AND final_price_paise IS NULL))`.
- `CHECK (final_price_paise IS NULL OR final_price_paise >= reserve_price_paise)`.

Indexes: `(historical_auction_event_id, outcome)`, `(buyer_franchise_id, historical_auction_event_id)`, `(player_id)`.

### `franchise_season_rosters`

One row per period a player is registered to a franchise for a season.

| Column | Type | Rules |
|---|---|---|
| `id` | UUID | PK |
| `franchise_id` | UUID | FK `franchises`, `ON DELETE RESTRICT` |
| `player_id` | UUID | FK `players`, `ON DELETE RESTRICT` |
| `season` | SMALLINT | Required |
| `acquisition_type` | ENUM `RETAINED`, `TRADE`, `AUCTION`, `REPLACEMENT` | Required |
| `player_auction_record_id` | UUID | FK `player_auction_records`, required when `acquisition_type = 'AUCTION'` |
| `contract_amount_paise` | BIGINT | Nullable; the retention or auction amount as published |
| `is_overseas` | BOOLEAN | Snapshot for the season, from a verified eligibility source |
| `effective_from` | DATE | Required |
| `effective_to` | DATE | Nullable (open-ended) |
| `end_reason` | ENUM `RELEASED`, `TRADED_OUT`, `INJURY_REPLACED`, `SEASON_END` | Nullable |
| `source_id` | UUID | FK `data_sources`, required |
| `dataset_version_id` | UUID | FK `dataset_versions`, required |
| `verification_status` | ENUM | Required |

Constraints:
- `CHECK (effective_to IS NULL OR effective_to >= effective_from)`.
- `CHECK (acquisition_type <> 'AUCTION' OR player_auction_record_id IS NOT NULL)`.
- A player cannot be on two franchises at once in one season and dataset version: exclusion constraint `EXCLUDE USING gist (player_id WITH =, season WITH =, dataset_version_id WITH =, daterange(effective_from, effective_to, '[]') WITH &&)` (requires the `btree_gist` extension; if not approved, enforce in the import validator).
- Squad size (R-03) and overseas cap (R-05) per franchise and season are cross-row rules, enforced by the import validator and reported as discrepancies.

Indexes: `(franchise_id, season)`, `(player_id, season)`, `(season, acquisition_type)`.

A live auction's starting state (carry-over squads and purses) is built from `franchise_season_rosters` rows effective on the auction date plus the per-team remaining purse snapshot, then frozen into `squad_players` and `franchise_purses` with acquisition type `CARRY_OVER`.

## Required constraints

- `franchises`: stable unique franchise code.
- `auction_participants`: unique `(auction_id, seat_number)` and unique `(auction_id, franchise_id)`; seat number constrained 1–10; `CHECK ((user_id IS NULL) <> (ai_profile_id IS NULL))` so every seat is exactly one human or one AI.
- `auctions`: `mode` is derived from human seat count at lock time (1 = `SOLO`, 2–9 = `HYBRID`, 10 = `MULTIPLAYER`) and stored for reporting; `room_id` FK to `multiplayer_rooms`. A room produces at most one live auction at a time.
- `multiplayer_rooms`: `seat_capacity = 10` check constraint; no configurable capacity.
- `room_participants`: unique `(room_id, seat_number)` and unique `(room_id, franchise_id)`.
- `franchise_purses`: unique `(auction_id, franchise_id)`, `starting_paise >= 0`, `spent_paise >= 0`, `remaining_paise >= 0`, `CHECK (remaining_paise = starting_paise - spent_paise)`.
- `squad_players`: unique `(auction_id, player_id)` to prevent a player being bought twice; unique acquisition reference where applicable.
- `auction_lots`: unique `(auction_id, lot_number)` and unique `(auction_id, player_id)`; `current_price_paise >= 0`; `leading_participant_id` FK; `CHECK (status <> 'SOLD' OR leading_participant_id IS NOT NULL)`; integer `version` column incremented on every accepted bid.
- `bids`: `amount_paise > 0`; unique `(lot_id, bid_sequence)`; unique idempotency key scoped to participant and auction; immutable accepted bid history.
- `auction_results`: unique `(auction_id, lot_id)` and player/lot consistency.
- `player_season_stats`: unique player/season/competition/stat-schema key.
- `auth_sessions`: unique refresh token hash; `family_id`, `replaced_by_id`, `revoked_at` and `revoked_reason`; revoked sessions cannot be rotated.
- All timestamps are `timestamptz` stored in UTC.
- Use `ON DELETE RESTRICT` for financial/audit history. Prefer soft deletion for users and catalog records.

Cross-row invariants such as total participants = 10 before auction start, overseas squad count <= configured cap and purse conservation must be enforced in domain services within transactions. Add database constraints wherever expressible. A trigger is not a substitute for clear domain validation.

## Indexes

- `users(lower(email))` unique; optionally `lower(username)` unique.
- `auth_sessions(user_id, expires_at)`, `auth_sessions(family_id)` and token hash unique.
- `auctions(status, created_at)`.
- `auction_participants(auction_id, franchise_id)` unique.
- `auction_lots(auction_id, status, lot_number)`.
- `bids(auction_id, lot_id, created_at)` and accepted bid sequence.
- `squad_players(auction_id, franchise_id, role)` and overseas flag.
- `player_season_stats(player_id, season, competition)`.
- `ai_decision_logs(auction_id, franchise_id, created_at)` and reason code.
- `auction_history(auction_id, sequence)` unique.
- `outbox_events(published_at, created_at)` partial index for unpublished rows.
- `notifications(user_id, read_at, created_at)`.

## Transactional requirements

- Bid acceptance, purse reservation, lot leader update and outbox insert are one atomic transaction.
- Lot close and squad/purse settlement are idempotent.
- Auction start requires exactly 10 distinct franchise seats, one participant per seat and valid purse rows.
- A sold result and squad acquisition are committed together.
- Do not decrement purse at bid time unless implementing an explicit reservation ledger. Simpler initial design: only winning settlement spends purse; validate affordability before accepting a bid.
- If using bid reservations, model reservation release and ensure no double-counting.
- Use row locks or serializable transactions for competing bids. Retry serialization failures safely.
- Store immutable snapshots of ruleset and dataset version IDs on each auction.
- Keep `auction_history` append-only. Corrections are compensating events, not silent updates.

## Migration policy

Never edit an Alembic migration that may already have been applied. Create a new migration for every schema change. Review generated SQL, indexes, backfill strategy, lock duration and downgrade behavior before applying to production. Backups and restore drills are required before destructive migrations.
