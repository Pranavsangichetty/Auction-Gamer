# CFAI Simulation Laboratory

## Objective

Evaluate competitiveness and robustness across hundreds or thousands of seeded auctions before exposing AI to human players. Simulations must be reproducible by seed, ruleset version, dataset version, engine version and personality configuration.

## Harness design

- `SimulationScenario`: ruleset, dataset version, initial squads/purses, player pool, lot order, room composition and scenario modifiers.
- `SeededAuctionRunner`: runs the same domain auction engine used in live play.
- `AgentFactory`: constructs CFAI profiles and deterministic PRNGs.
- `ScenarioMutator`: creates controlled stress cases without changing ground-truth source data.
- `MetricsCollector`: calculates auction, squad and decision metrics.
- `ExperimentRegistry`: stores code version, config hash, seed range and output artifacts.
- `ReplayInspector`: reconstructs every bid and decision from immutable event history.

Do not implement a second simplified auction rules engine for tests. The simulation must call the production domain rules and bid validator.

## Required scenario families

1. AI budget exhaustion: one or more agents face constrained purse and remaining legal slots.
2. Human bait bidding: a scripted human agent raises price on low marginal-value players to test AI discipline.
3. Premium player undervaluation: high-value player with role scarcity tests whether AI recognizes replacement scarcity.
4. Low-value overpayment: abundant or low-contribution player tests ceiling discipline.
5. Incomplete squads: agents approach the end with missing mandatory role coverage.
6. Role imbalance: excess batters, no wicketkeeper or inadequate bowling combinations.
7. Overseas limit: repeated overseas purchases test squad cap enforcement.
8. AI-versus-AI competition: multiple profiles compete for the same scarce role.
9. Strategic walk-away: the next bid crosses calculated ceiling and the AI must pass.
10. Sparse/unverified data: agent must reduce confidence or pass rather than invent a value.
11. Simultaneous bid race: concurrent commands must serialize and only legal state transitions commit.
12. Timer boundary: bids immediately before/after server deadline.
13. Duplicate command: replayed idempotency key must not double-charge.
14. Room fill: all human/AI seat combinations from 1 to 10 must create exactly 10 seats.

## Metrics and definitions

| Metric | Definition / target direction |
|---|---|
| Squad legality rate | Percentage of completed squads satisfying every active ruleset constraint; target 100% |
| Squad completeness | Fraction of required roster slots/role coverage satisfied; target high and report distribution |
| Playing XI strength | Constrained XI score using versioned role models; compare across agents and seeds |
| Spend efficiency | Estimated squad contribution divided by purse spent; compare against baseline |
| Overpayment | Paid amount minus model fair value, normalized by fair value; report median and tail |
| Regret | Difference between achieved squad value and best feasible squad under same auction information; lower is better |
| Win-rate distribution | Simulated tournament win rate by personality; detect dominance and imbalance |
| Walk-away discipline | Fraction of decisions that pass when next bid exceeds ceiling; target 100% |
| Budget completion | Fraction that can complete a legal squad within remaining purse |
| Role imbalance | Weighted unmet role requirements at auction end |
| Invalid bid rate | AI-generated commands rejected by authoritative validator; target 0 |
| Determinism | Identical input snapshot + seed + versions yields identical decision trace |

Do not set universal performance thresholds before a baseline exists. Establish baseline distributions, then approve thresholds. Hard invariants (legality, no overspend, no duplicate player) are 100% requirements.

## Experiment protocol

- Run at least 1,000 seeds per core profile comparison once runtime permits.
- Use common seed sets when comparing personalities to reduce variance.
- Include mixed personality tournaments and homogeneous personality tournaments.
- Run ablation tests: remove opponent model, reserves, role valuation or uncertainty penalty one at a time.
- Report confidence intervals for win rates and metric distributions.
- Compare against baselines: random legal bidder, greedy highest-value bidder and simple role-needs bidder.
- Keep training/tuning seeds separate from holdout evaluation seeds.
- Persist engine commit, dependency lock hash and dataset checksum.
- Publish failures with seed, event trace and minimized reproduction scenario.

## Release gates

- Zero illegal squads across the release simulation suite.
- Zero purse violations and duplicate player acquisitions.
- Zero accepted bids after server deadline.
- 100% deterministic replay for fixed versioned inputs.
- AI must pass when next bid exceeds walk-away ceiling.
- No personality can gain advantage by bypassing shared validation.
- Win-rate and spend-efficiency disparities reviewed for unintended dominant strategies.
