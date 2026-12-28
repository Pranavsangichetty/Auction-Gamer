# Auction Gamer — Phase 0.1 Decision Report

- **Date:** 2026-12-28
- **Project root:** `Auction-Gamer-Cortex-Starter/` (the nested directory, as approved)
- **Scope:** resolve Phase 0 blockers and finalize specifications. No application code, models, migrations, dependencies or git operations.
- **Phase 0 report:** `docs/PHASE_0_AUDIT_REPORT.md` is preserved unchanged.

---

## 1. Decisions finalized

| ID | Decision | Where recorded |
|---|---|---|
| DEC-1 | **Game modes.** Solo = 1 human + 9 AI. Hybrid = 2–9 humans with AI in every remaining seat. Multiplayer = 10 humans. Every auction has exactly 10 franchises. Mode is derived from human seat count at room lock and stored for reporting. | `README.md` (already correct), `docs/PROJECT_VISION.md`, `CORTEX_CODE_PROMPT.md`, `docs/DATABASE.md` |
| DEC-2 | **Money.** All internal INR amounts are 64-bit integers of whole paise (`BIGINT`, Python `int`, `*_paise` field names). Integer-only authoritative arithmetic. `Decimal` only at the import parsing boundary with exact conversion. Display in lakh below ₹1 crore and crore at or above ₹1 crore (₹25 lakh, ₹2 crore). | `docs/DATABASE.md` "Money representation", `docs/ARCHITECTURE.md`, `docs/AUCTION_RULES.md`, `docs/AI_STRATEGY.md`, `docs/IPL_2026_DATA.md`, `backend/README.md` |
| DEC-3 | **Historical tables.** `historical_auction_events`, `player_auction_records` and `franchise_season_rosters` are defined with columns, relationships, constraints and indexes. They are documentation only. | `docs/DATABASE.md` |
| DEC-4 | **`WITHDRAW` removed.** CFAI actions are `PASS`, `OPEN_BID` and `RAISE`. Accepted bids cannot be retracted, so declining to continue is a `PASS`. | `docs/AI_STRATEGY.md` |
| DEC-5 | **Reason code renamed** to `PURSE_RESERVE_PROTECTED`. | `docs/AI_STRATEGY.md` |
| DEC-6 | **Auction aggregate renamed** from `auction_events` to `auctions` to avoid confusion with event tables (Phase 0 finding D-3). | `docs/DATABASE.md` |
| DEC-7 | **Phase 0 deliverable location** is `docs/` as approved by the owner, replacing the earlier `docs/audit/` suggestion. | `docs/IMPLEMENTATION_PLAN.md` |

Money conversion reference (exact): ₹1 = 100 paise. ₹1 lakh = 10,000,000 paise. ₹1 crore = 1,000,000,000 paise. ₹125 crore = 125,000,000,000 paise, which is above the 32-bit signed limit of 2,147,483,647, so `INTEGER` is forbidden for money.

---

## 2. Official IPL rules verified

All sources were retrieved with `web_fetch` on 2026-12-28. The full register with ruleset handling is in `docs/AUCTION_RULES.md` "Rules register".

| ID | Rule | Value | Source URL | Published | Status |
|---|---|---|---|---|---|
| R-01 | Auction type | Mini-auction; retained and traded squads carry forward | https://www.iplt20.com/news/article/tata-ipl-2026-player-retentions-announced | 15 Nov 2025 | VERIFIED |
| R-02 | Franchise count | 10 | same | 15 Nov 2025 | VERIFIED |
| R-03 | Maximum squad size | 25 | same ("each team allowed to have a maximum squad of 25 players") | 15 Nov 2025 | VERIFIED |
| R-05 | Overseas squad maximum | 8 | same (derived) and https://www.iplt20.com/auction/2026 | 15 Nov 2025 | VERIFIED_DERIVED |
| R-07 | Total auction purse per franchise | ₹125 crore | retention advisory (derived) | 15 Nov 2025 | VERIFIED_DERIVED |
| R-08 | Remaining purse per franchise | Team-specific table | retention advisory | 15 Nov 2025 | VERIFIED |
| R-09 | 2026 salary cap | ₹151 crore (not an auction purse) | https://www.iplt20.com/news/article/ipl-governing-council-announces-tata-ipl-player-regulations-2025-27 | 28 Sep 2024 | VERIFIED |
| R-12 | Registration and shortlist | 1,390 registered; 350 shortlisted (240 Indian, 110 overseas) | https://www.iplt20.com/news/article/tata-ipl-2026-player-auction-list-announced | 9 Dec 2025 | VERIFIED |
| R-13 | Reserve price brackets | ₹30, 40, 50, 75, 100, 125, 150 and 200 lakh | same | 9 Dec 2025 | VERIFIED |
| R-14 | Overseas registration eligibility | Overseas player not registering for the big auction is ineligible the following year | player regulations advisory | 28 Sep 2024 | VERIFIED |
| R-15 | Withdrawal sanction | 2-season ban for a bought player who withdraws before the season | same | 28 Sep 2024 | VERIFIED |
| R-16 | Uncapped Indian definition | 5-calendar-year rule | same | 28 Sep 2024 | VERIFIED |
| R-18 | Trades | Traded players marked (T) in retained squads | retention advisory | 15 Nov 2025 | VERIFIED |
| R-25 | Event facts | 77 sold; ₹215.45 crore spent; 38 uncapped sold | auction portal | Retrieved 2026-12-28 | VERIFIED |

### Derivation evidence

**R-07 total purse (retained spend + remaining purse, ₹ crore, from the retention table):** CSK 81.6 + 43.4, DC 103.2 + 21.8, GT 112.1 + 12.9, KKR 60.7 + 64.3, LSG 102.05 + 22.95, MI 122.25 + 2.75, PBKS 113.5 + 11.5, RCB 108.6 + 16.4, RR 108.95 + 16.05, SRH 99.5 + 25.5. Every row sums to exactly 125. The table total is 1012.45 + 237.55 = 1250. No official sentence states "₹125 crore for 2026"; the regulations advisory states ₹120 crore for 2025 only. That is why this is VERIFIED_DERIVED and not VERIFIED.

**R-05 overseas cap (retained overseas + overseas slots available):** CSK 4 + 4, DC 3 + 5, GT 4 + 4, KKR 2 + 6, LSG 4 + 4, MI 7 + 1, PBKS 6 + 2, RCB 6 + 2, RR 7 + 1, SRH 6 + 2. Every row equals 8. Post-auction squads on the portal show 7 or 8 overseas players for every team and never more than 8. The governing clause text has not been obtained.

**R-08 remaining purse snapshot (₹ crore, pre-auction):** CSK 43.4, DC 21.8, GT 12.9, KKR 64.3, LSG 22.95, MI 2.75, PBKS 11.5, RCB 16.4, RR 16.05, SRH 25.5. These are recorded here as evidence only. They have **not** been entered into `data/ipl_2026/franchises_template.csv`; that happens through the Phase 2 import workflow with a stored raw source and checksum.

---

## 3. Rules that remain unconfirmed

| ID | Rule | Finding | Implementation impact |
|---|---|---|---|
| R-04 | Minimum squad size | No official 2026 source retrieved. The previously drafted value of 18 is not sourced. | End-of-auction legality check and CFAI "budget completion" reserve need a minimum. Historical mode is blocked. Simulation may use a visibly labelled `game_assumption`. Owner must approve the assumed value. |
| R-06 | Overseas playing XI maximum | Match playing conditions PDF returned **HTTP 403**. | Affects only CFAI probable-XI estimation and Phase 9 XI legality, not bidding. Use labelled `game_assumption` until the PDF is obtained manually. |
| R-11 | Minimum purse spend or reserve-per-slot rule | Not found in any retrieved source. | Not enforced. If one exists, the validator would need an extra affordability check. |
| R-17 | 2026 mini-auction retention limit | The 6 retentions/RTM rule (max 5 capped, 2 uncapped) is for the 2025 mega-auction. No 2026 cap is stated. | Mega-auction limits are not applied. Retained squads are imported as data and bounded only by R-03 and R-05. |
| R-19 | No RTM in 2026 | Stated only by the Mumbai Indians explainer (SECONDARY). | No RTM flow is built. Low risk because no RTM is the conservative choice. |
| R-20 | Replacement player rules | Not retrieved. | Out of auction scope. Not modelled. |
| R-21 | Bid increment ladder | No official source retrieved. | **Critical for Phase 3.** Every bid validation depends on it. Must be an owner-approved `game_assumption` shown in the room rules summary. |
| R-22 | Lot order | Capped batters first and no marquee set, from the MI explainer (SECONDARY). | Lot order stays configurable; default labelled `secondary_verified`. |
| R-23 | Accelerated rounds | After the first 70 players franchises nominate unsold players, from the MI explainer (SECONDARY). | Optional configurable phase labelled `secondary_verified`. |
| R-24 | Lot clock and anti-snipe | No official value exists publicly (live auctioneer discretion). | Always a `game_assumption`. |
| R-26 | Overseas players sold | The official portal shows 29 in text and 28 in its statistics tile. | CONFLICTING. Not used as a simulation validation target until resolved by player-level import. |

---

## 4. Database documentation changes

All in `docs/DATABASE.md`. No models or migrations were created.

1. Replaced the undecided `NUMERIC(12,2)` or paise statement with a **Money representation** section (DEC-2).
2. Added core-entity rows for `historical_auction_events`, `player_auction_records` and `franchise_season_rosters`.
3. Added a **Historical auction and roster tables** section:
   - `historical_auction_events`: `auction_type` enum `MINI` or `MEGA` so rule profiles cannot be mixed; unique `(season, auction_type, held_on)`.
   - `player_auction_records`: FKs to event, player, buyer franchise, source and dataset version; unique `(event, player, dataset_version)`; checks tying `SOLD` to buyer and price, tying non-sold outcomes to null buyer and price and requiring `final_price_paise >= reserve_price_paise`; three indexes.
   - `franchise_season_rosters`: acquisition type `RETAINED`, `TRADE`, `AUCTION` or `REPLACEMENT`; auction acquisitions must reference a `player_auction_records` row; date-range check; a `btree_gist` exclusion constraint to prevent one player on two franchises at once (with a validator fallback if the extension is not approved); three indexes.
   - Explained how a live auction's carry-over state is frozen from these tables into `squad_players` and `franchise_purses`.
   - These tables are read-only to gameplay.
4. Renamed `auction_events` to `auctions` and added `mode` derivation and `room_id` FK.
5. Added the human-or-AI XOR check on `auction_participants`.
6. Converted purse constraints to paise and added `remaining_paise = starting_paise - spent_paise`.
7. Added lot leader FK, sold-requires-leader check and `version` column on `auction_lots`; `(lot_id, bid_sequence)` unique and `amount_paise > 0` on `bids`.
8. Added refresh-token family columns to `auth_sessions` and a `family_id` index.
9. Required `timestamptz` in UTC for all timestamps.

`docs/IPL_2026_DATA.md` now points to these definitions and states exact `Decimal` to paise conversion at import.

---

## 5. Documentation consistency fixes

| Issue | Fix | File |
|---|---|---|
| Hybrid defined as 1–9 humans | Changed to 2–9 humans and 8–1 AI seats | `docs/PROJECT_VISION.md`, `CORTEX_CODE_PROMPT.md` |
| `WITHDRAW` listed in pipeline but not in output contract | Removed and explained | `docs/AI_STRATEGY.md` |
| `PURSERESERVE_PROTECTED` | Renamed `PURSE_RESERVE_PROTECTED` | `docs/AI_STRATEGY.md` |
| `*_minor` money fields | Renamed `*_paise` and documented as 64-bit integers | `docs/AI_STRATEGY.md` |
| `app/data_import/` missing from architecture | Added | `docs/ARCHITECTURE.md` |
| Mixed Decimal or integer money wording | Unified on integer paise | `docs/ARCHITECTURE.md`, `docs/AUCTION_RULES.md`, `backend/README.md`, `docs/IPL_2026_DATA.md` |
| Unsourced 18 and 8 squad values | Replaced by sourced rules register with explicit status | `docs/AUCTION_RULES.md` |
| "29 overseas sold" stated as fact | Marked conflicting (portal shows 29 and 28) | `docs/AUCTION_RULES.md` |
| `docs/audit/` deliverable path | Updated to approved `docs/` location | `docs/IMPLEMENTATION_PLAN.md` |

Deliberately unchanged: `CORTEX_CODE_PROMPT.md` still lists five `docs/audit/` deliverables, because it is the historical Phase 0 prompt and the owner's override is recorded here and in `IMPLEMENTATION_PLAN.md`.

No-Oxford-comma rule: applied to all new text. See verification in section 8.

---

## 6. Folder and git readiness

- The nested `Auction-Gamer-Cortex-Starter/` directory is treated as the project root. No files were moved.
- Created `.gitignore` covering environment and secret files (keeping `.env.example`), key files, Python virtual environments, Python caches and tool output, `node_modules/`, build output (`dist/`, `build/`, `.next/`, `out/`), local databases (`*.db`, `*.sqlite*`, `pgdata/`), logs and IDE or OS temporary files (including `.snowflake/`).
- **Git was not initialized and no commit was made.**

**Proposed git action (awaiting approval):**
1. From the project root, run `git init -b main`.
2. Run `git status` to confirm no ignored files appear.
3. Stage everything and create one baseline commit titled "Phase 0 and 0.1: starter pack, audit and decisions".
4. Do not add a remote or push until you supply one.

Recommended IDE action: open the nested `Auction-Gamer-Cortex-Starter/` folder as the workspace root so relative paths match the docs.

---

## 7. Files changed

| File | Action | Reason |
|---|---|---|
| `docs/PHASE_0_1_DECISION_REPORT.md` | Created | Required deliverable |
| `.gitignore` | Created | Git readiness (section 6) |
| `docs/AUCTION_RULES.md` | Modified | Sourced rules register, conflicting overseas count, paise bids |
| `docs/DATABASE.md` | Modified | Money policy, historical tables, constraints and indexes, `auctions` rename |
| `docs/AI_STRATEGY.md` | Modified | `WITHDRAW` removal, reason code rename, paise fields |
| `docs/ARCHITECTURE.md` | Modified | `app/data_import/` module, paise money convention |
| `docs/PROJECT_VISION.md` | Modified | Hybrid 2–9 |
| `docs/IPL_2026_DATA.md` | Modified | Table pointers, exact paise conversion |
| `docs/IMPLEMENTATION_PLAN.md` | Modified | Approved audit report location |
| `CORTEX_CODE_PROMPT.md` | Modified | Hybrid 2–9 |
| `backend/README.md` | Modified | Paise money rule |
| `FILE_MANIFEST.md` | Regenerated | Checksums for changed and new tracked files |
| `docs/PHASE_0_AUDIT_REPORT.md` | Unchanged | Preserved as required |

Unchanged starter-pack files: `README.md`, `assets/README.md`, `frontend/README.md`, `data/ipl_2026/README.md`, all three CSV templates, `docs/3D_EXPERIENCE.md`, `docs/AI_SIMULATION_LAB.md`, `docs/SECURITY.md` and `docs/TESTING.md`.

Original baseline checksums of modified files (from the pre-change manifest) are retained here for traceability:

| File | Original SHA-256 |
|---|---|
| `CORTEX_CODE_PROMPT.md` | `4be07f7c32fcad4fd7188fbf3861b0e2069801762a1ac60dce6d5e88222db3eb` |
| `backend/README.md` | `95980221d92d7543e200926d9d0122c8626a1dae9c387fb973fde3ac6eaa536a` |
| `docs/AI_STRATEGY.md` | `63dae797dc11954f9f3ed93166afcc74e47a0b4b9c3a72f0ee77da18b6453b2c` |
| `docs/ARCHITECTURE.md` | `0396a32da21c3bebe7e524f0c8b912d60d43a9e552246dd46780cc34f403404d` |
| `docs/AUCTION_RULES.md` | `27fa1ecd3982bd34ce47bd4de411ef3810d45ca9aea27a9629a225388015d532` |
| `docs/DATABASE.md` | `5802a6342b134540ee99659c9fe78f2ade616b5855e740ddecc36e40fea81777` |
| `docs/IMPLEMENTATION_PLAN.md` | `ebfb235e69b3cf067b2abbcf49e9fa2d98ffdc0b0ae8c2789a919f5f35ae3cfc` |
| `docs/IPL_2026_DATA.md` | `a8265ad233f3f5bfcc73cff8d3c4665105a1a902b63ff670e0dc9f81ffb9af7e` |
| `docs/PROJECT_VISION.md` | `94139ba1cd6267036aeec80b24f26f02f28bfda7cdf104ce58b3f08758c51d62` |

---

## 8. Actual verification results

| # | Check | Command or method | Result |
|---|---|---|---|
| 1 | Fetch retention advisory | `web_fetch` | HTTP 200; table extracted |
| 2 | Fetch auction portal | `web_fetch` | HTTP 200; overseas sold shows 29 and 28 |
| 3 | Fetch player regulations 2025–27 | `web_fetch` | HTTP 200 |
| 4 | Fetch auction list advisory | `web_fetch` | HTTP 200 |
| 5 | Fetch MI explainer | `web_fetch` | HTTP 200 |
| 6 | Fetch 2026 match playing conditions PDF | `web_fetch` | **HTTP 403 AccessDenied**: not verified |
| 7 | Purse and overseas derivations | Manual arithmetic on fetched table (section 2) | All 10 rows sum to ₹125 crore and 8 overseas |
| 8 | Pre-change manifest comparison | `Get-FileHash` against `FILE_MANIFEST.md` | 9 files changed (all intentionally edited); all others matched |
| 9 | Stale-term scan | Grep for `WITHDRAW\b`, `PURSERESERVE`, `NUMERIC`, `_minor`, `1–9 humans`, `\| 1–9` and `` auction_events` `` outside the Phase 0 reports | **0 matches** (the `WITHDRAWN` historical outcome enum is intentional and distinct from the removed AI action) |
| 10 | Manifest regeneration and re-verification | `Get-FileHash` script | Run after this report is written; result reported in the final chat summary |
| 11 | Oxford comma scan | Grep heuristic `word, phrase, and/or` across the project | 1 match in this report, fixed. 1 pre-existing match in the Phase 0 report quoting a numeric sentence, not a list. A regex cannot prove absence |

Not run: no application, test, lint or database command, because no code exists. PostgreSQL remains unavailable (Docker daemon not running).

---

## 9. Remaining blockers

| Blocker | Blocks | Needed to clear |
|---|---|---|
| R-21 bid increment ladder | Phase 3 | Owner-approved `game_assumption` ladder or an official source |
| R-04 squad minimum | Phase 3 legality and Phase 4 reserves | Owner-approved assumption or official regulation text |
| R-06 overseas XI limit | Phase 4 XI estimation and Phase 9 | Manually download the playing conditions PDF and store it with a checksum |
| PostgreSQL not available | Phase 1 integration tests | Start Docker Desktop or install PostgreSQL locally |
| Git not initialized | Phase 1 change tracking | Approve the proposed git action (section 6) |
| Phase 0 Phase 1 prerequisites still open | Phase 1 | Auth design approval (Phase 0 report 8.1), same-site deployment, Python package manager choice and email provider decision |

---

## 10. Phase 1 readiness recommendation

**Ready for Phase 1 once three owner actions are complete:** approve the authentication design and same-site deployment from the Phase 0 report, choose the Python package manager and make PostgreSQL available locally. Approving the git action is strongly recommended before Phase 1 begins.

R-04, R-06 and R-21 do not block Phase 1 (authentication and foundation). They block Phase 3 and later.

Phase 0.1 is complete. No Phase 1 work has started. Waiting for owner approval.
