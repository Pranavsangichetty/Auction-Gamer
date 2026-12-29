# Phase 4A Completion Report: CFAI Core Decision Engine

## 1. Initial state

- `main` and `origin/main` were both at `8fd1c9b` (Phase 3.2 report update), with a clean working tree.
- The Alembic head was `0005_realtime_hardening`.
- 200 backend tests were passing.

## 2. Implemented functionality

A new package `backend/app/cfai/` holds the first deterministic Competitive Franchise Auction Intelligence engine. For one AI franchise and the open lot it returns BID (the next legal amount) or PASS. Every decision includes the maximum justified bid, the valuation and reason codes.

- **Pure and deterministic.** `engine.decide()` takes frozen dataclasses and returns a frozen `Decision`. It has no clock, no randomness, no database access and no LLM. The same inputs always give the same decision.
- **Integer paise only.** Valuation factors are integer basis points (10,000 bp is 1.0x). The product is floored once, so no float is involved.
- **Reuses the auction engine.** The next legal bid comes from `rules.next_bid_amount`. The purse reserve comes from `bidding.max_affordable_bid`, which is the same function the authoritative validator uses. A test walks a lot upward and confirms that `validate_bid` accepts every AI BID.
- **Season-specific rules.** Rules are read only from the auction's frozen `EffectiveRules`. Nothing is copied from another season or filled with a default.
- **Read-only database bridge.** `context.decide_for_franchise()` builds the inputs from committed auction state: the balance, squad entries, current lot and the player's auction record. It never writes.
- **Not wired into the live auction.** No AI bid is submitted automatically yet, so existing auction behaviour is unchanged.

## 3. Decision logic

1. **Lot state.** The auction must be `BIDDING_OPEN`, the lot must be `BIDDING` and this franchise must not already be leading.
2. **Required data.** The rules `squad_max`, `overseas_squad_max`, `no_overspend` and `bid_increment_ladder` must have values, and `no_overspend` must be true. The player needs a known role, capped status, overseas flag and a positive reserve price. The franchise state must be consistent.
3. **Hard constraints.** The franchise must have a free squad slot, and an overseas slot when the player is overseas.
4. **Affordability.** `affordable = remaining purse - (squad_min - (squad + 1)) * purse_reserve_per_open_slot`, using the validator's own function. When `squad_min` or the reserve rule is not configured, nothing is reserved and the decision says so.
5. **Valuation.** `reserve price x capped factor x role factor x need factor x overseas factor`.
   - The need factor is a premium when the franchise is below its role target and a discount when it is at or above the target.
   - Squad players with an unknown role are ignored rather than guessed.
6. **Maximum justified bid.** `min(valuation, purse share cap, affordable)`. The purse share cap is a configurable share of the affordable purse (30% by default).
7. **Outcome.** The AI bids the next legal amount only if it is within the remaining purse, affordability, valuation and the share cap. Otherwise it walks away with the first limit that failed.

### Reason codes

| Group | Codes |
|---|---|
| PASS for lot state | `AUCTION_NOT_ACCEPTING_BIDS` `LOT_NOT_OPEN` `ALREADY_LEADING` |
| PASS for missing data | `RULE_MISSING` (with `details.missing_rules`) `OVERSPEND_RULE_NOT_ENFORCED` `PLAYER_ROLE_UNKNOWN` `PLAYER_CAPPED_STATUS_UNKNOWN` `PLAYER_OVERSEAS_STATUS_UNKNOWN` `RESERVE_PRICE_INVALID` `FRANCHISE_STATE_INVALID` |
| PASS for constraints | `SQUAD_FULL` `OVERSEAS_LIMIT_REACHED` `PURSE_INSUFFICIENT` `PURSE_RESERVE_PROTECTED` |
| PASS for walk-away | `PRICE_EXCEEDS_VALUATION` `PRICE_EXCEEDS_PURSE_SHARE` |
| BID | `WITHIN_MAX_JUSTIFIED_BID` |
| Informational | `ROLE_GAP` `ROLE_SURPLUS` `RESERVE_RULE_NOT_CONFIGURED` `RULES_INCLUDE_SIMULATION_ASSUMPTIONS` (with `details.simulation_assumptions`) |

The primary reason is always first. The details also include `next_bid_paise`, `affordable_paise`, `protected_reserve_paise`, `purse_share_cap_paise` and the valuation config code.

### Unconfirmed 2026 defaults

The engine does not approve them. With no preset selected, the 2026 rules have no increment ladder and every decision is `PASS / RULE_MISSING`. When an auction runs on the simulation preset, every decision carries `RULES_INCLUDE_SIMULATION_ASSUMPTIONS` and lists the assumed keys.

### Valuation config

`ValuationConfig` (`CFAI_BASELINE_V1`) is CFAI tuning rather than an IPL rule. It is not owner-approved. Its defaults are listed below.

| Factor | Default |
|---|---|
| Capped status | capped 3.0x, uncapped 1.5x, associate 1.2x |
| Role | 1.0x for every role (no performance data exists to justify more) |
| Role targets | 6 batters, 6 bowlers, 4 all-rounders and 2 wicketkeepers |
| Need | 1.25x below target, 0.6x at or above target |
| Overseas | 1.0x |
| Purse share cap | 30% of the affordable purse |

## 4. Files changed

| File | Change |
|---|---|
| `backend/app/cfai/__init__.py` | new package |
| `backend/app/cfai/engine.py` | valuation, role gaps, constraints and decisions |
| `backend/app/cfai/context.py` | read-only loader from auction state |
| `backend/tests/test_cfai_engine.py` | 26 tests |
| `docs/PHASE_4A_COMPLETION_REPORT.md` | this report |

There is no migration, existing migrations were not modified and no existing module was changed.

## 5. Tests executed

All commands were run on 29 December 2026 against PostgreSQL 16 with the backend virtual environment (`uv` is not on this machine's PATH).

| Command | Result |
|---|---|
| `python -m pytest tests/test_cfai_engine.py` | 26 passed |
| `python -m pytest` (full suite) | **226 passed**, exit 0, in 3 min 39 s (200 existing plus 26 new) |
| `python -m ruff check .` | All checks passed |
| `python -m ruff format --check .` | 94 files already formatted |
| `python -m alembic check` | No new upgrade operations detected |

The new tests cover the following:
- valuation arithmetic and configurable factors
- role gap and surplus
- purse reserve protection and remaining purse
- squad and overseas limits
- the maximum justified bid
- walk-away at the valuation and at the purse share cap
- lot-state passes
- missing rules, player data and franchise state
- 50-run repeatability
- agreement with `validate_bid`
- a live-auction integration test proving the decision is read-only

**Fixed during the run:** the first test run failed five assertions because the test literals were ten times too small. The engine output was correct. The literals now use `CRORE` and `LAKH`. Ruff flagged `PASS = "PASS"` as a possible password (S105), which is a false positive and has a scoped `noqa`.

## 6. Known limitations

- **No performance data.** Valuation uses only reserve price, capped status, role and overseas status, because `player_season_stats` holds no verified statistics yet. Role factors are therefore neutral.
- **Wicketkeepers.** A player's role comes from `primary_role` only, and `is_wicketkeeper` is not yet used for role gaps.
- **Not connected to the auction.** Nothing calls the engine automatically yet, and no API endpoint exposes it.
- **One baseline config.** There are no personalities, opponent modelling or simulation laboratory, as scoped.
- **Opening bid only for jump bids.** When jump bids are allowed the engine still bids only the next increment.
- **No playable 2025 auction.** IPL 2025 still cannot run, so CFAI there is limited to a safe PASS.
- **Unapproved defaults.** The 2026 simulation preset and the CFAI baseline factors are both awaiting owner approval.

## 7. Recommended next step

Phase 4B, after your approval:
- wire the engine into AI seats through the existing bid validator and an idempotent submission path
- approve or change the `CFAI_BASELINE_V1` factors
- then add the six personalities as `ValuationConfig` variants

## 8. Git

- **Phase 4A commit:** `f79a6b33d7eaa29bfbbe0d3e8fc3acc218544eef` (`feat: add deterministic CFAI core decision engine`), 6 files, on top of `8fd1c9b`.
- **Before committing:** the staged diff contained only the five new files and the manifest. No file under `backend/alembic` was touched, and a secret scan of the diff found nothing. New files were normalised to LF.
- **Manifest:** regenerated. It adds the five new entries, and every existing hash is unchanged.
- **Push:** `git merge-base --is-ancestor origin/main HEAD` confirmed a fast-forward. A plain `git push origin main` (no force) reported `8fd1c9b..f79a6b3  main -> main`.
- **Hashes:** local `main`, `origin/main` and `git ls-remote origin refs/heads/main` all returned `f79a6b33d7eaa29bfbbe0d3e8fc3acc218544eef`.
- **Follow-up commit:** this section was filled in by `docs: record Phase 4A commit and push verification`, which changes only this report and the manifest.
