# Auction Gamer — Phase 3 Completion Report

- **Date:** 2026-12-28
- **Scope:** auction rules engine and authoritative bidding only. No AI bidding logic, no 3D presentation and no Phase 4 work.
- **Status:** **COMPLETE.** Simulation assumptions await owner approval (section 2).
- **Commit:** local only; the hash is in the chat summary. Not pushed.

---

## 1. Auction rules verified

The engine ruleset `IPL_2026_MINI_HISTORICAL` v1 lives in `backend/app/auctions/rules.py`. It is persisted to `auction_rulesets` with a SHA-256 hash and frozen into every auction as `effective_rules`.

Every rule carries:
- rule identifier
- engine key
- value and unit
- description
- source URL
- status
- effective season (2026)
- whether it is officially confirmed
- whether the engine needs it to run

No new official source was found in this phase, so the verified values are those established in Phase 0.1 and Phase 2:

| Rule | Value | Status | Source |
|---|---|---|---|
| Franchise count (R-02) | 10 | OFFICIAL | Retention announcement |
| Maximum squad (R-03) | 25 | OFFICIAL | Retention announcement |
| Overseas squad maximum (R-05) | 8 | OFFICIAL_DERIVED | Retention table (8 for all ten teams) |
| Total purse (R-07) | ₹125 crore | OFFICIAL | Auction overview |
| Retained expenditure and available purse (R-08) | Per franchise from `franchise_seasons` | OFFICIAL | Retention announcement |
| No overspend (R-10) | Enforced | OFFICIAL_DERIVED | Purse figures |
| Eligible players (R-12) | Official 2026 auction list (369) | OFFICIAL | Auction list |
| Base prices (R-13) | ₹30 to 200 lakh brackets; opening bid equals reserve | OFFICIAL | Auction list announcement |
| RTM (R-19) | Disabled | SECONDARY | MI explainer |
| Lot order (R-22) | Official list serial order | SECONDARY | MI explainer |
| Sold procedure | Highest bidder at clock expiry, or host hammer; charged once at settlement | Engine design (R-10) | — |
| Completion | Every lot resolved, or every squad full | Engine design | — |

`GET /api/v1/auction-rulesets` exposes the full list.

## 2. Unconfirmed rules and their handling

| Rule | Status | Handling |
|---|---|---|
| Minimum squad (R-04) | UNCONFIRMED, value none | Optional. When set, it drives the maximum-affordable-bid reserve and the completion report |
| Playing XI overseas limit (R-06) | UNCONFIRMED | Stored only; it is a match rule, not a bidding rule |
| Purse reserve per open slot (R-11) | UNCONFIRMED | Optional; used only together with the squad minimum |
| Replacement players (R-20) | UNCONFIRMED | Not modelled; out of auction scope |
| **Bid increments (R-21)** and jump bids | UNCONFIRMED, essential | Must be supplied before lock |
| **Unsold re-presentation (R-23)** | UNCONFIRMED, essential | Must be supplied; later rounds are blocked when false |
| **Lot timer (R-24):** open and reset seconds | UNCONFIRMED, essential | Must be supplied before lock |

Enforcement:
- An auction cannot lock while any essential rule lacks a value (readiness check `essential_rules_configured`).
- `HISTORICAL` mode is rejected with `RULES_UNVERIFIED` whenever an essential rule is not officially confirmed, and simulation assumptions cannot be combined with it. **No auction can currently be marked historically accurate.**
- Officially confirmed and secondary-source rules cannot be overridden (`RULE_LOCKED`).

**Simulation preset `IPL_2026_SIM_ASSUMPTIONS_V1`.** This is a labelled engine default, *not official and not owner-approved*:

| Setting | Value |
|---|---|
| Squad minimum | 18 |
| Playing XI overseas maximum | 4 |
| Reserve per unfilled slot | ₹30 lakh |
| Increments | ₹5 lakh below ₹1 crore; ₹10 lakh from ₹1 crore; ₹20 lakh from ₹2 crore; ₹25 lakh from ₹5 crore |
| Jump bids | Not allowed |
| Unsold players | May return in a later round |
| Lot clock | 30 seconds, resetting to 15 seconds after each bid |

Selecting the preset marks each value `SIMULATION_ASSUMPTION` and the auction `SIMULATION`. Hosts may also supply individual values instead. Approve or replace these values before player-facing use.

## 3. Auction lifecycle

`backend/app/auctions/lifecycle.py` holds the transition table; `backend/app/auctions/service.py` is the only code that changes state.

```text
CREATED → CONFIGURING → READY → RUNNING
RUNNING | SOLD | UNSOLD → PLAYER_PRESENTED → BIDDING_OPEN → SOLD | UNSOLD
RUNNING | SOLD | UNSOLD → COMPLETED
any live state → PAUSED → (the state it paused from)
any non-terminal state → CANCELLED
```

- Invalid transitions raise `INVALID_TRANSITION` (409). Every transition happens inside a transaction that holds the auction row lock and appends an ordered event.
- One documented exception: withdrawing the current lot before any bid returns the auction to `RUNNING`.
- Lot states are `QUEUED`, `PRESENTED`, `BIDDING`, `SOLD`, `UNSOLD` and `WITHDRAWN`.

## 4. Financial architecture

- All amounts are `BIGINT` paise and all arithmetic is integer addition, subtraction and comparison.
- The lock step builds one `auction_franchise_balances` row per franchise from the verified Phase 2 season record:
  - `total_purse_paise` (₹125 crore)
  - `retained_spend_paise`
  - `starting_purse_paise` (the remaining purse)
  - `spent_paise`
  - `remaining_purse_paise`
- A database check enforces `remaining = starting - spent`, and no money column can go negative. Their sum is ₹237.55 crore (tested).
- The carry-over squad (173 players) is copied into `auction_squad_entries` with overseas flags.
- **Maximum affordable bid** is the remaining purse minus the reserve for unfilled minimum-squad slots, when those rules are configured.
- **Settlement** happens in one transaction that:
  1. re-checks purse, squad size and overseas quota;
  2. charges the winning bid once;
  3. adds the squad entry;
  4. updates the counts;
  5. writes the result;
  6. closes the lot;
  7. emits `lot.sold`, `purse.updated` and `squad.updated`.
- **Double-sale protection:**
  - unique `(auction_id, player_id)` on squad entries;
  - a partial unique index on `SOLD` results;
  - one result per lot.
- Rejected bids touch no financial row (tested).

## 5. Bid validation architecture

`backend/app/auctions/bidding.py` is a pure validator over locked rows. The same function will serve AI bids in Phase 4.

The checks run in this order, each with a stable reason code:
1. auction accepting bids (`AUCTION_NOT_ACCEPTING_BIDS`)
2. lot is current and open (`LOT_NOT_OPEN`)
3. before the server deadline (`BIDDING_CLOSED`)
4. expected lot version matches (`STALE_STATE`)
5. not already leading (`ALREADY_LEADING`)
6. above the current bid (`BID_NOT_HIGHER`)
7. exactly the next increment (`BID_NOT_NEXT_INCREMENT`), or at least it when jump bids are allowed (`BID_BELOW_INCREMENT`)
8. squad capacity (`SQUAD_FULL`)
9. overseas quota (`OVERSEAS_LIMIT_REACHED`)
10. maximum affordable bid (`INSUFFICIENT_PURSE`)

Authorization runs before validation: `NOT_PARTICIPANT` (403) for anyone without a seat.

## 6. Database changes

Migration `0003_auction_engine` creates 10 tables:

| Table | Key protections |
|---|---|
| `auction_rulesets` | Unique (code, version) and SHA-256 |
| `auctions` | Status, rule-mode and mode checks; paused-from consistency; `current_lot_id` foreign key; counters |
| `auction_participants` | Seats 1 to 10; unique seat; unique franchise; one seat per user; human-has-user and AI-has-none check |
| `auction_franchise_balances` | Unique franchise; purse conservation; non-negative; overseas within squad |
| `auction_squad_entries` | Unique player per auction (no double sale); auction entries need a lot |
| `auction_lots` | Unique number; unique (player, round); bid at least reserve; leader-bid pairing; sold-has-leader; queue and deadline indexes |
| `auction_bids` | Unique (lot, sequence); unique (participant, idempotency key); positive amount; **trigger blocks UPDATE, DELETE and TRUNCATE** |
| `auction_bid_rejections` | Audit log; unique (participant, idempotency key) |
| `auction_results` | One per lot; one SOLD per player; buyer-and-price consistency |
| `auction_events` | Unique (auction, sequence) |

Existing franchise, player, season, season-record and auction-list rows are reused by foreign key; nothing is duplicated.

## 7. API endpoints

All endpoints sit under `/api/v1` and require a bearer token. The full table is in `backend/README.md`.

| Group | Endpoints |
|---|---|
| Rules | `GET /auction-rulesets` |
| Creation and configuration | `POST /auctions`, `GET /auctions`, `PUT /auctions/{id}/configuration` |
| Seats | `POST /auctions/{id}/join`, `.../participants/host-seat`, `.../participants/fill-ai`, `DELETE .../participants/{seat}` |
| Readiness and lifecycle (host) | `GET .../readiness`, `POST .../lock`, `.../start`, `.../pause`, `.../resume`, `.../rounds/next`, `.../complete`, `.../cancel` |
| Lots (host) | `POST .../lots/present`, `.../lots/{lot}/open`, `.../sell`, `.../unsold`, `.../withdraw` |
| Bids (seated human) | `POST .../lots/{lot}/bids` |
| Reads (members) | `GET .../state`, `.../bids`, `.../results`, `.../events?after=`; host only: `.../bid-rejections` |
| Real time | `POST .../ws-ticket`, `WS .../ws?ticket=` |

Access rules:
- Ordinary participants receive 403 on every host control.
- Non-members receive 404, so auction ids cannot be probed.
- The join code is shown to the host only.

## 8. WebSocket implementation

`backend/app/auctions/realtime.py`:

- **Authentication:** a 60-second ticket JWT (audience `auction-gamer-ws`) bound to the user, session and auction, issued only to members. The access token is never placed in a URL.
  - On connect the server re-checks session revocation, user status and membership, and repeats the check every 30 seconds.
  - An untrusted `Origin` is rejected with 4403; a bad or revoked ticket with 4401.
- **Protocol:**
  - The server first sends `{"type": "snapshot", "sequence", "state"}`, then `{"type": "event", "sequence", "event_type", "payload"}` for every committed event in order.
  - The client may send `ping`, `{"type": "resync", "after": n}` (replays up to 500 missed events) or `{"type": "resync"}` (fresh snapshot).
  - Client messages are limited to 2 KB.
- **Event types:**
  - auction lifecycle: `auction.created`, `.configured`, `.locked`, `.started`, `.paused`, `.resumed`, `.completed`, `.cancelled`;
  - seats: `participant.joined` and `.left`;
  - lots: `lot.presented`, `bidding.opened`, `bid.accepted`, `lot.sold`, `lot.unsold`, `lot.withdrawn`;
  - accounting: `purse.updated`, `squad.updated`;
  - rounds: `round.started`.
- **Delivery:** the database event log is the source of truth. After commit, the hub wakes local connections; a 1-second poll covers missed wake-ups and other processes.
- **Server clock:** an API-process background task closes expired lots every 0.25 s, independent of any client. Verified live: a lot sold 3.0 s after the last bid with no client action.
- **Proxy:** the socket also works through the Next.js proxy on port 3000 (verified live).

## 9. Concurrency protection

- Every mutation takes `SELECT ... FOR UPDATE` on the auction row first, so all writes to one auction serialise in PostgreSQL. The lot and balance rows are locked as well.
- **Stale requests:** `expected_lot_version` must match the lot version.
- **Duplicates and replays:** each bid carries an idempotency key unique per participant.
  - Repeating an accepted key returns the original bid.
  - Reusing a key with a different amount is `IDEMPOTENCY_KEY_REUSED`.
  - Repeating a rejected key returns the same rejection.
- **Late bids:** the deadline is checked against server time inside the lock.
- **Clock and host races:** both run `hammer` under the same lock, which re-checks status, so resolution is idempotent.
- **Tested on real PostgreSQL with threads:**
  - 10 participants bidding the same amount simultaneously: exactly 1 accepted and 9 `STALE_STATE`, with 1 bid row;
  - 5 simultaneous replays of one key: 1 bid.

## 10. Security assessment

| Area | Status |
|---|---|
| Authorization | Host or admin for controls; seat owner for bids; members for reads; 404 for non-members; admin role only via CLI |
| Seat ownership | Derived from the authenticated user; client-supplied franchise or participant ids are never trusted for bids |
| Join codes | Compared in constant time; a wrong code looks like a missing auction |
| Input validation | Strict Pydantic bodies (`extra=forbid`); bounded amounts; key pattern; rule values validated by type and range |
| Ledger integrity | Immutable accepted bids by trigger; rejections audited separately |
| WebSocket | Short-lived ticket, origin check, membership and session re-validation, message size cap |
| Secrets | None added; staged diff scanned (section 14) |

## 11. Test results

The final full run took 123.8 s on PostgreSQL 16.15 and exited with code 0.

| Suite | Tests | Result |
|---|---:|---|
| `test_auctions.py` (new) | 49 | 49 passed in 40.75 s |
| All backend tests | **161** | **161 passed, 0 failed, 0 skipped** |

The 49 auction tests cover:
- **Rules:** historical-mode block, locked rules, labelling, ladder
- **Lifecycle:** transition table (13 cases); invalid API transitions
- **Participants:** exactly 10; invalid allocation; no-human rejection; 1, 2, 3 and 10 human combinations; seats frozen after lock
- **Money:** balances from verified data; maximum affordable bid
- **Bidding:** flow and validation; rejected bids leave money unchanged; overspend; overseas limit; squad capacity
- **Settlement:** sold processing; database double-sale block; unsold and withdrawn; rerun rule
- **Clock:** server clock and late bids; pause freezes the clock
- **Concurrency and integrity:** concurrent bids; duplicate and concurrent replays; immutable ledger; settlement rollback; completion
- **Access and real time:** unauthenticated access; non-member and participant access; WebSocket snapshot, events and resync; WebSocket rejection of bad tickets, foreign auctions, bad origins and revoked sessions
- **Regression:** Phase 2 catalogue unchanged

Other checks:

| Check | Result |
|---|---|
| `ruff check .` and `ruff format` | All checks passed; 71 files unchanged |
| `alembic check` | No new upgrade operations detected |
| `alembic current` | `0003_auction_engine (head)` |
| Live smoke against the running servers | Lock READY; bid 201; events in order; sold by the server clock after 3.0 s; KKR charged ₹2 crore; WebSocket through the proxy connected |
| Frontend `npm run lint`, `npm run typecheck` and `npm run build` | Exit 0; 11 static pages |
| `npm audit` | 0 vulnerabilities |

## 12. Phase 1 regression results

- All 47 Phase 1 tests pass within the 161.
- `0001_initial_auth` is unchanged.
- User and session fingerprints in the development database are identical before and after `0003`.

## 13. Phase 2 regression results

- All 65 Phase 2 tests pass within the 161.
- `0002_catalog_history` is unchanged (`git diff` is empty).
- Development database fingerprints of players, auction records and rosters are identical before and after `0003`.
- `test_auctions_do_not_modify_phase2_catalogue` proves a full lock, bid and sale leaves five catalogue tables byte-identical.

## 14. Files changed

**Created**
- `backend/app/auctions/{__init__,rules,models,lifecycle,bidding,service,snapshot,realtime,router}.py`
- `backend/alembic/versions/20261228_0003_auction_engine.py`
- `backend/tests/test_auctions.py`
- this report

**Modified**
- `backend/app/main.py` (lifespan: event hub and server clock)
- `backend/app/api/v1/router.py` (routes)
- `backend/app/core/config.py` (clock settings)
- `backend/app/db/models.py` (registry)
- `backend/tests/conftest.py` (clock off; cleanup of auction tables)
- `backend/.env.example` and `backend/README.md`
- `docs/AUCTION_RULES.md` and `docs/DATABASE.md`
- `FILE_MANIFEST.md`

The frontend is unchanged.

## 15. Migration details

`0003_auction_engine` revises `0002_catalog_history`.

- **Upgrade:** creates the 10 tables, then adds `fk_auctions_current_lot_id_auction_lots` once both sides exist (the two tables reference each other). It then creates the `auction_bids_immutable()` function with its UPDATE, DELETE and TRUNCATE triggers.
- **Downgrade:** drops the triggers, function and circular foreign key first, then the tables.
- **Process:** the file was formatted and linted *before* it was applied. The only change after application is the repository-wide normalisation of line endings to LF before commit (no content change). The test suite runs downgrade-to-base and upgrade-to-head on every run.
- **From this commit `0003` is applied and must not be edited.**

## 16. Known limitations

1. **Simulation values are unapproved.** Bid increments, lot timers, the squad minimum and re-presentation are engine assumptions.
2. **No auction UI.** The implementation plan mentions a 2D auction floor for this phase, but your Phase 3 brief did not list frontend deliverables. The API and WebSocket are ready for it; I recommend building it with Phase 6 (solo mode) or as a short Phase 3.1.
3. **AI seats never bid.** They exist as participant records; their bidding arrives in Phase 4 through the same validator.
4. **Single-writer lock per auction.** Every bid serialises on one auction row. That is correct and simple, and well within the 10-seat scale; throughput per auction is bounded by one transaction at a time.
5. **The clock runs inside every API process** that has it enabled. Duplicates are safe because resolution locks and re-checks, but production should run the clock on one dedicated worker.
6. **WebSocket tickets are not single-use.** They are bound to user, session and auction and expire after 60 s. Fan-out across instances relies on the 1-second database poll; there is no broker.
7. **Withdrawn and unsold outcomes are host decisions.** No official withdrawal procedure was sourced.
8. **Accelerated rounds are simplified.** The re-present rule offers all unsold players of the finished round; franchise nomination of players (R-23) is not modelled.

## 17. Phase 4 readiness

**Ready.** CFAI can plug into the engine through:
- `service.submit_bid(..., participant_override=<AI participant>)`, which uses the same validator and ledger;
- the snapshot and event stream as its observation feed;
- `max_affordable_bid` and `next_bid_amount` for walk-away and increment logic;
- AI participant seats, already allocated with an `ai_profile_code` placeholder.

Before Phase 4 you need to:
1. Approve this report.
2. Approve or replace the simulation preset values (section 2).
3. Decide whether the 2D auction floor UI should come before or with Phase 6.
4. Settle the open Phase 2 items: data licensing, 2 open conflicts and 8 identity flags.

Phase 3 is complete. No Phase 4 work has started. Waiting for owner approval.
