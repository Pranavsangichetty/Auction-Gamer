# CFAI — Competitive Franchise Auction Intelligence

## Mission

Competitive Franchise Auction Intelligence (CFAI) models a franchise management group. It values players in context, identifies roster gaps, prices alternatives and chooses whether to bid, raise or walk away. It is not a random bidding bot.

## Deterministic decision pipeline

For each open lot:

1. **Snapshot:** capture ruleset version, dataset version, current lot, public bids, franchise purse, slots, squad and opponent public state.
2. **Feature validation:** reject or mark missing/unverified player features. Do not substitute invented performance values.
3. **Player valuation:** estimate role-adjusted expected contribution and uncertainty from verified IPL data.
4. **Squad need:** score batting, bowling, wicketkeeping, all-rounder, pace/spin and probable XI gaps.
5. **Budget allocation:** calculate remaining purse after protected reserves for unfilled critical roles.
6. **Alternatives:** estimate replacement quality and expected availability of alternatives.
7. **Opponent model:** estimate which franchises need the role, can afford the player and are likely to continue bidding.
8. **Walk-away calculation:** calculate maximum justified bid after opportunity cost and reserve constraints.
9. **Action selection:** `PASS`, `OPEN_BID` or `RAISE`. There is no separate `WITHDRAW` action: accepted bids cannot be retracted in an ascending auction, so declining to continue is a `PASS`. CFAI re-evaluates a lot only when a new committed event arrives.
10. **Validation:** run the same backend bid validator used for human commands. Invalid action becomes `PASS` with a reason code.
11. **Audit:** persist feature snapshot hash, valuation, bid ceiling, chosen action, reason codes, strategy version and random seed.

AI decisions are deterministic for a fixed state snapshot, strategy version and seed. Any randomized tie-breaking uses an explicit seeded PRNG.

## Player evaluation

Use separate, interpretable features:
- Role: batter, wicketkeeper-batter, pace bowler, spin bowler, all-rounder and specialist sub-role.
- Verified historical IPL performance: runs, balls faced, strike rate, batting average, wickets, overs, economy, bowling average, strike rate, dot-ball rate, phase splits and fielding data when sourced.
- Recency and sample size: season weighting, appearances, role stability and uncertainty intervals.
- Availability/eligibility only when sourced.
- Context: batting position, bowling phase, venue/conditions only where data quality supports it.

Do not collapse all roles into one raw score. Maintain role-specific contribution models and confidence. A player with sparse IPL history should carry higher uncertainty rather than a fabricated baseline.

## Squad and XI construction

Compute:
- role coverage and redundancy
- batting depth and left/right balance if verified
- wicketkeeper coverage
- pace/spin options and powerplay/middle/death coverage
- Indian/overseas composition
- likely XI strength subject to playing conditions
- bench depth and injury/availability uncertainty

The probable XI is a constrained optimization problem. Select the highest-value legal XI under role coverage and overseas playing limit. Keep the XI estimate distinct from the legally registered squad.

## Purse allocation and reserves

For franchise `f`:
- `P_f`: available purse
- `S_f`: remaining squad slots
- `R_f,r`: protected reserve for role `r`
- `C_f`: contingency reserve
- `V_p,f`: marginal value of player `p` to franchise `f`
- `A_p,f`: best available replacement value
- `OC_p,f`: opportunity cost of buying `p` now rather than later

A transparent ceiling can be expressed as:

`walk_away(p,f) = min(affordable_cap, marginal_value_cap, reserve_safe_cap)`

Where:
- affordable cap preserves enough purse for at least one legal completion path
- marginal value cap is based on expected contribution over the best alternative
- reserve-safe cap protects critical role reserves and minimum roster completion
- current bid increments are applied only after calculating the maximum justified price

No bid is permitted if the next legal bid exceeds the ceiling.

## Opponent model

For each rival:
- infer unmet role needs from public squad
- calculate purse and slots remaining
- estimate affordability of the next bid
- estimate role urgency and likely ceiling from observed auction behavior
- account for personality profile without assuming private human strategy

Opponent models are probabilistic estimates, never authoritative facts. Avoid collusion or hidden information advantages.

## Six personalities

Personality is a bounded parameter vector applied to valuation weights, risk tolerance and reserve allocation. It cannot modify rules, affordability or validation.

| Personality | Strategic signature | Guardrail |
|---|---|---|
| Strategic Buyer | Patient, high opportunity-cost sensitivity, waits for value | Must still fill critical roles before options disappear |
| Aggressive Bidder | Higher early participation and controlled pressure | Hard walk-away ceiling and purse completion reserve |
| Bowling Specialist | Values pace/spin and bowling-phase coverage | Cannot ignore legal batting/keeper needs |
| Young Talent Hunter | Upside and age-potential preference when age/data are verified | Uncertainty penalty; no invented potential |
| Balanced Franchise | Diversified role coverage and moderate risk | Avoids redundant purchases |
| Data-Driven Bidder | Strong evidence weighting, confidence intervals and replacement models | Missing data lowers confidence and may trigger pass |

## Decision output contract

```json
{
  "action": "PASS | OPEN_BID | RAISE",
  "proposed_bid_paise": 0,
  "walk_away_paise": 0,
  "player_value": 0.0,
  "confidence": 0.0,
  "reason_codes": ["ROLE_ALREADY_COVERED", "NEXT_BID_EXCEEDS_CEILING"],
  "strategy_version": "cfai-v1",
  "feature_snapshot_hash": "sha256:...",
  "seed": 12345
}
```

The example is a schema illustration, not a live decision or player valuation. Monetary fields are 64-bit integers in whole paise.

## Reason-code catalogue

- `ROLE_NEED_HIGH`
- `ROLE_ALREADY_COVERED`
- `XI_UPGRADE`
- `XI_NO_MARGINAL_GAIN`
- `VALUE_BELOW_PRICE`
- `NEXT_BID_EXCEEDS_CEILING`
- `PURSE_RESERVE_PROTECTED`
- `INSUFFICIENT_REMAINING_SLOTS`
- `OVERSEAS_LIMIT_REACHED`
- `ALTERNATIVE_EXPECTED_BETTER_VALUE`
- `OPPONENT_PRICE_PRESSURE`
- `PLAYER_DATA_UNVERIFIED`
- `PLAYER_SAMPLE_TOO_SMALL`
- `UNCERTAINTY_TOO_HIGH`
- `BUDGET_COMPLETION_RISK`
- `PASS_FOR_FUTURE_LOT`
- `AUCTION_STATE_CHANGED`
- `VALIDATOR_REJECTED_ACTION`

## AI fairness and observability

AI sees only information available to all participants plus its own franchise strategy configuration. It must not read hidden human preferences, private chat or undisclosed future lots unless the auction rules explicitly make that information public. Store the decision snapshot and explanation. Expose concise rationale without leaking internal opponent estimates that would undermine multiplayer fairness.

LLMs may phrase commentary from committed events. They must not calculate or submit bids, alter valuations, choose a winner or mutate auction state.
