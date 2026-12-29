# Auction Rules — IPL 2026 Mini-Auction Profile

## Source-grounded historical frame

The official IPL 2026 retention announcement states: 173 retained players (49 overseas), 77 available slots, combined auction purse ₹237.55 crore, maximum squad size 25 and auction date 16 December 2025 in Abu Dhabi. The official IPL auction portal reports 77 players sold and aggregate spend of ₹215.45 crore. The same portal page states 29 overseas players sold in its overview text and 28 in its statistics tile. Phase 2 traced the difference to one player record and uses 29 (see R-26). Sources:
- https://www.iplt20.com/news/article/tata-ipl-2026-player-retentions-announced
- https://www.iplt20.com/auction/2026

These are historical facts, not values to hard-code as every franchise's starting purse. Each team's purse depends on its retained/traded squad and official auction accounting.

The 2025–27 IPL player regulations announcement states the 2026 salary cap is ₹151 crore. Salary cap and auction purse are different concepts. The 2026 retention announcement's team-specific auction purses are the correct source for historical team purse snapshots. Source:
- https://www.iplt20.com/news/article/ipl-governing-council-announces-tata-ipl-player-regulations-2025-27

A franchise-published explainer for the 2026 auction states that RTM cards were not available in the mini-auction. Use official governing documents as the authority if a complete official auction handbook is obtained:
- https://www.mumbaiindians.com/amp/news/ipl-2026-auction-purse-slots-everything-you-need-to-know-mumbai-indians-cricket

## Historical profile versus playable simulation

The product's default preset is named `IPL_2026_MINI_SIM_V1`. It is a historically informed simulation profile, not a claim to reproduce every private auctioneer procedure. Each parameter must carry:
- value
- unit
- provenance class: `official`, `official_event_fact`, `secondary_verified`, `game_assumption` or `unverified`
- source URL and retrieval date
- verification status
- ruleset version

Do not invent or infer an exact rule where source evidence is absent. Block production imports until required parameters are reviewed.

## Rules register (verified in Phase 0.1)

All sources below were retrieved on 2026-12-28. Status values: `VERIFIED` (stated in an official source), `VERIFIED_DERIVED` (computed exactly from official figures with no counter-example), `SECONDARY` (stated only by a franchise or other non-governing source), `CONFLICTING` and `UNCONFIRMED`. Full evidence is in `docs/PHASE_0_1_DECISION_REPORT.md`.

Source keys:
- **[RET]** TATA IPL 2026 Player Retentions Announced, IPL media advisory, published 15 Nov 2025: https://www.iplt20.com/news/article/tata-ipl-2026-player-retentions-announced
- **[LIST]** TATA IPL 2026 Player Auction List Announced, IPL media advisory, published 9 Dec 2025: https://www.iplt20.com/news/article/tata-ipl-2026-player-auction-list-announced
- **[PORTAL]** TATA IPL Auction 2026 portal: https://www.iplt20.com/auction/2026
- **[REG]** IPL Governing Council announces TATA IPL Player Regulations 2025-27, IPL media advisory, published 28 Sep 2024: https://www.iplt20.com/news/article/ipl-governing-council-announces-tata-ipl-player-regulations-2025-27
- **[MI]** Mumbai Indians explainer, published 15 Dec 2025: https://www.mumbaiindians.com/amp/news/ipl-2026-auction-purse-slots-everything-you-need-to-know-mumbai-indians-cricket
- **[MPC]** TATA IPL 2026 Match Playing Conditions PDF: https://documents.iplt20.com/bcci/documents/1774265031558_TATA_IPL_2026_Match_Playing_Conditions.pdf (returned HTTP 403 on retrieval; content not verified)

| ID | Rule area | 2026 mini-auction value | Source | Status | Ruleset handling |
|---|---|---|---|---|---|
| R-01 | Auction type | Mini-auction; retained and traded squads carry forward | [RET] | VERIFIED | `official` |
| R-02 | Franchise count | 10 | [RET] | VERIFIED | `official` |
| R-03 | Squad maximum | 25 players per franchise | [RET] | VERIFIED | `official` |
| R-04 | Squad minimum | Not stated in any retrieved official source | none | UNCONFIRMED | Blocked for historical mode. Simulation may use a labelled `game_assumption` |
| R-05 | Overseas squad maximum | 8 per franchise. For all 10 teams retained overseas plus available overseas slots equals 8 and every post-auction squad on [PORTAL] has 7 or 8 overseas players | [RET] [PORTAL] | VERIFIED_DERIVED | `official_event_fact`; governing clause text not yet obtained |
| R-06 | Overseas playing XI maximum | 4 is widely reported | [MPC] not retrievable | UNCONFIRMED | Match eligibility only, not a bidding cap. Used by CFAI XI estimation as `game_assumption` until verified |
| R-07 | Auction purse per franchise (total) | ₹125 crore. For all 10 teams retained spend plus remaining purse equals ₹125 crore. Phase 2: the official auction overview page description also states "an increased ₹125-crore salary cap" | [RET] [PORTAL] | VERIFIED | The overview uses the term "salary cap" for the auction purse; [REG] defines the salary cap differently (₹151 crore), so the label differs between official sources |
| R-08 | Remaining auction purse per franchise | Team-specific values in the [RET] table (₹2.75 crore to ₹64.3 crore) | [RET] | VERIFIED | Import per team. Never assign identical purses |
| R-09 | Salary cap | ₹151 crore for 2026 (auction purse plus incremental performance pay plus match fees) | [REG] | VERIFIED | Not an auction constraint. Do not use as purse |
| R-10 | Purse constraint during bidding | A franchise cannot commit more than its remaining purse | [RET] purse figures | VERIFIED_DERIVED | Enforced by bid validator |
| R-11 | Minimum purse spend or reserve-per-slot rule | Not stated in any retrieved official source | none | UNCONFIRMED | Do not enforce in historical mode |
| R-12 | Registration and shortlist | 1,390 registered and 350 shortlisted (240 Indian and 110 overseas) | [LIST] | VERIFIED | Player pool must come from the official auction list |
| R-13 | Reserve (base) price brackets | ₹30, 40, 50, 75, 100, 125, 150 and 200 lakh. Highest is ₹2 crore | [LIST] | VERIFIED | Opening bid equals the player's reserve price |
| R-14 | Overseas registration eligibility | An overseas player who does not register for the big auction is ineligible for the following year's auction | [REG] | VERIFIED | Data-import eligibility check, not a live bid rule |
| R-15 | Post-auction withdrawal sanction | A player bought who makes himself unavailable before the season is banned for 2 seasons | [REG] | VERIFIED | Out of scope for live auction. Record only |
| R-16 | Uncapped Indian definition | Capped Indian becomes uncapped if he has not played in an international starting XI in the previous 5 calendar years and holds no BCCI central contract | [REG] | VERIFIED | Import classification rule |
| R-17 | Retention limits | The 6 retentions or RTMs framework (max 5 capped and 2 uncapped) applies to the 2025 mega-auction cycle. No 2026 mini-auction retention cap is stated | [REG] | UNCONFIRMED for 2026 | Do not apply mega-auction limits. Retained squads are imported as data, bounded only by R-03 and R-05 |
| R-18 | Trades | Traded players appear in 2026 squads marked (T) | [RET] | VERIFIED | Imported as roster acquisition type `TRADE` |
| R-19 | RTM | No RTM in the 2026 mini-auction | [MI] | SECONDARY | No RTM flow in `IPL_2026_MINI_SIM_V1` |
| R-20 | Replacement players | No replacement rule retrieved | none | UNCONFIRMED | Out of scope for the auction. Not modelled |
| R-21 | Bid increments | No official increment ladder retrieved | none | UNCONFIRMED | Must be a labelled `game_assumption` shown before play |
| R-22 | Lot order | Capped batters first; no marquee set | [MI] | SECONDARY | Configurable lot order; default follows [MI] with `secondary_verified` label |
| R-23 | Accelerated rounds | After the first 70 players franchises nominate unsold players for accelerated rounds | [MI] | SECONDARY | Optional configurable phase; label `secondary_verified` |
| R-24 | Lot clock and anti-snipe | No official value | none | UNCONFIRMED | `game_assumption` |
| R-25 | Event facts | 77 sold, ₹215.45 crore spent, 38 uncapped sold | [PORTAL] | VERIFIED | Benchmark facts only |
| R-26 | Overseas players sold | 29. Phase 2 found the cause of the 29 versus 28 difference: the official player record for Rachin Ravindra (nationality New Zealand) carries `isOverseas=false`. Counting by nationality gives 29, matching the published text | [PORTAL] | VERIFIED (conflict documented) | 29 is used. The tile value 28 and the flag error stay in `source_conflicts` |

**Important:** Rules marked UNCONFIRMED must not be silently assigned a value. A development simulation may use explicitly labelled provisional assumptions and must show them in the room rules summary. Historical-fidelity mode remains blocked for R-04, R-21 and R-24 until official sources are captured.

## Domain lifecycle

Implemented in Phase 3 (`backend/app/auctions/lifecycle.py`). Auction states: `CREATED → CONFIGURING → READY → RUNNING`, then per lot `PLAYER_PRESENTED → BIDDING_OPEN → SOLD | UNSOLD`, back to `PLAYER_PRESENTED` for the next lot or `COMPLETED`. `PAUSED` is reachable from any live state and returns to the state it paused from. `CANCELLED` is terminal from any non-terminal state.

Lot states: `QUEUED → PRESENTED → BIDDING → SOLD | UNSOLD`, plus `WITHDRAWN` for a player removed before any bid. No client can set lifecycle state directly; only host commands and the server clock move it.

## Engine ruleset (Phase 3)

The engine ruleset `IPL_2026_MINI_HISTORICAL` version 1 (`backend/app/auctions/rules.py`) holds every rule with its value, source URL, status and effective season (2026). Officially confirmed rules cannot be overridden. Unconfirmed rules have no value.

| Engine key | Register | Value | Status | Engine-essential |
|---|---|---|---|---|
| `franchise_count` | R-02 | 10 | OFFICIAL | yes |
| `squad_max` | R-03 | 25 | OFFICIAL | yes |
| `squad_min` | R-04 | none | UNCONFIRMED | no |
| `overseas_squad_max` | R-05 | 8 | OFFICIAL_DERIVED | yes |
| `overseas_xi_max` | R-06 | none | UNCONFIRMED | no (match rule, not a bidding rule) |
| `total_purse` | R-07 | ₹125 crore | OFFICIAL | yes |
| `starting_purse_source` | R-08 | each franchise's verified remaining purse | OFFICIAL | yes |
| `no_overspend` | R-10 | true | OFFICIAL_DERIVED | yes |
| `purse_reserve_per_open_slot` | R-11 | none | UNCONFIRMED | no |
| `player_pool` | R-12 | official 2026 auction list (369) | OFFICIAL | yes |
| `reserve_price_brackets_lakh` | R-13 | 30 to 200 lakh | OFFICIAL | yes |
| `rtm_enabled` | R-19 | false | SECONDARY | no |
| `replacements_enabled` | R-20 | false | UNCONFIRMED | no (out of auction scope) |
| `bid_increment_ladder` | R-21 | none | UNCONFIRMED | yes |
| `jump_bids_allowed` | R-21 | none | UNCONFIRMED | yes |
| `lot_order` | R-22 | auction list serial order | SECONDARY | no |
| `unsold_rerun_allowed` | R-23 | none | UNCONFIRMED | yes |
| `lot_open_seconds` | R-24 | none | UNCONFIRMED | yes |
| `bid_reset_seconds` | R-24 | none | UNCONFIRMED | yes |

An auction locks only when every engine-essential rule has a value. Because five essential rules are unconfirmed, an auction can currently run only in `SIMULATION` mode with explicitly supplied values. `HISTORICAL` mode is rejected with `RULES_UNVERIFIED` until every essential rule is officially confirmed.

**Simulation preset `IPL_2026_SIM_ASSUMPTIONS_V1` (not official and not yet owner-approved):**
- squad minimum 18
- playing XI overseas maximum 4
- ₹30 lakh reserved per unfilled minimum-squad slot
- increments of ₹5 lakh below ₹1 crore, ₹10 lakh from ₹1 crore, ₹20 lakh from ₹2 crore and ₹25 lakh from ₹5 crore
- no jump bids
- unsold players may return in a later round
- lot clock of 30 seconds, resetting to 15 seconds after each bid

Each selected value is stored with status `SIMULATION_ASSUMPTION` in the auction's frozen rules.

## Season rulesets (Phase 3.1)

Every season has its own ruleset. Values are never copied between seasons: a rule has a value only when a source for that season gives one. The 2026 ruleset above is unchanged (same SHA-256), so existing auctions keep the exact rules they were created with.

| Season | Ruleset | Sourced values | Everything else |
|---|---|---|---|
| 2022 | `IPL_2022_MEGA` v1 | 10 franchises ([official overview](https://www.iplt20.com/auction/2022)) | UNCONFIRMED, no value |
| 2023 | `IPL_2023_MINI` v1 | 10 franchises ([official overview](https://www.iplt20.com/auction/2023)) | UNCONFIRMED, no value |
| 2024 | `IPL_2024_MINI` v1 | 10 franchises; ₹100 crore salary cap ([official overview](https://www.iplt20.com/auction/2024)) | UNCONFIRMED, no value |
| 2025 | `IPL_2025_MEGA` v1 | 10 franchises; ₹120 crore salary cap ([official overview](https://www.iplt20.com/auction/2025)) | UNCONFIRMED, no value |
| 2026 | `IPL_2026_MINI_HISTORICAL` v1 | see the table above | see the table above |
| 2027 | `IPL_2027_CONFIGURABLE` v1 | none | UNCONFIRMED, no value |

The salary cap is recorded as `total_purse`. Whether it equals the auction purse after retentions is a separate rule (`starting_purse_source`) that stays unconfirmed for those seasons.

**Versioning.** A new rule value means a new ruleset version. An auction stores the ruleset row id and a frozen copy of its effective rules, so a later version never changes an existing auction. New auctions use the newest version for their season unless `ruleset_version` is given. A ruleset from another season is rejected with `RULESET_SEASON_MISMATCH`, and the database rejects it as well.

**Historical mode** needs, for the chosen season: every essential rule officially confirmed, a format marked `VERIFIED_OFFICIAL`, data status `VERIFIED` or `PARTIALLY_VERIFIED`, an imported auction list and franchise records with purses. No season meets this yet.

**Simulation mode** needs the season's real auction list and franchise records. Unconfirmed rules may be filled with labelled assumptions; presets are bound to the seasons they were written for. Only 2026 qualifies today. Every outcome the engine produces, in either mode, is labelled `result_type: SIMULATED`, because it comes from this game and not from the real auction.

## Phase 3.2 rule review

**IPL 2025, ruleset `IPL_2025_MEGA` version 2.** Added while importing the official 2025 data; version 1 is unchanged.

| Engine key | Value | Status | Source |
|---|---|---|---|
| `franchise_count` | 10 | OFFICIAL | official 2025 auction overview |
| `total_purse` | ₹120 crore | OFFICIAL | Player Regulations 2025-27 ("auction purse ... INR 120 Crore for IPL 2025") |
| `starting_purse_source` | each franchise's purse minus its retention spend | OFFICIAL_DERIVED | official team totals on the 2025 auction overview |
| `player_pool` | official 2025 auction list (577 rows) | OFFICIAL | auction list PDF dated 19.11.24 |
| `reserve_price_brackets_lakh` | 30, 40, 50, 75, 100, 125, 150 and 200 | OFFICIAL | 2025 auction list announcement |
| `rtm_enabled` | true (not modelled by the engine) | OFFICIAL | Player Regulations 2025-27 (six retentions or RTMs) |
| `squad_max`, `overseas_squad_max`, `no_overspend` | none | UNCONFIRMED | not stated in any reviewed 2025 source |

Simulation cannot fill those last three because they are not configurable, and the sources also do not name the retained players. `GET /api/v1/seasons/2025/eligibility` therefore reports `RETAINED_PLAYERS_UNNAMED` and `RULES_MISSING_NOT_CONFIGURABLE`, and `POST /api/v1/auctions` for 2025 returns `SEASON_DATA_INCOMPLETE`.

**IPL 2026, the five unconfirmed essential rules.** Every cached official source for 2026 was searched for bid increments, jump bids, lot timers, timer resets and unsold re-entry: the retention article, the auction list announcement, the auction overview, the sold and unsold pages and the 2025-27 regulations. None of them states any of these rules. Three likely official article addresses returned HTTP 404. A parallel search of secondary sources was started but did not finish, so no secondary finding is claimed.

The rules therefore stay `UNCONFIRMED`, they stay configurable as labelled `SIMULATION_ASSUMPTION` values, and historical mode stays locked. The real IPL auction is run by an auctioneer, and none of the reviewed sources describes a fixed lot clock; the engine's lot timer exists only because an online game needs one.

## Bid rules

- All bids are INR values represented as 64-bit integer paise (₹1 lakh = 10,000,000 paise; ₹1 crore = 1,000,000,000 paise).
- Bid must exceed current bid by the configured next legal increment.
- Bidder must own the franchise seat.
- Franchise must have sufficient available purse and at least one legal roster slot.
- Overseas player acquisition must not breach the configured overseas squad cap.
- A franchise at maximum squad size cannot bid.
- A bid received after the authoritative server deadline is rejected.
- If an extension rule is configured, it is deterministic and based on server time.
- No RTM flow in the 2026 mini-auction profile.
- The winning bid is charged once, atomically with result and squad acquisition.
- No AI or LLM can bypass the same validations.

## Simulation-specific configurable settings

Bid increments, opening bid, lot clock duration, anti-snipe extension, pause policy and tie/technical-failure policy must be versioned. If the exact 2026 operational values are not verified, label them `game_assumption` and expose them in the room's rules summary before play.

## Invariants before auction start

1. Exactly 10 distinct IPL franchises.
2. Exactly 10 participants, one per franchise.
3. Every empty human seat is filled by an AI profile.
4. Every purse and carry-over squad is imported from the selected dataset version or explicitly created for a custom simulation.
5. All configured legal limits have verified provenance or are visibly marked as simulation assumptions.
6. Every lot references one unique player in the auction pool.
7. Ruleset and dataset versions are frozen for the auction.

## Settlement

On sold lot: write final result, add player to squad and deduct the full winning bid from the franchise auction purse in one transaction. For any special fee cap or remittance rule, store both bid amount and player salary amount separately only after the exact rule is verified. Never conflate winning bid with player remuneration.
