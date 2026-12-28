# Project Vision

## Product

Auction Gamer is a competitive, immersive IPL franchise-owner simulation. A player takes control of a franchise, builds a squad through a live auction and competes against human owners and strategically distinct AI franchise management teams.

The experience should combine the tension and legibility of a professional auction broadcast with the strategic depth of roster construction. It must not feel like a generic CRUD dashboard.

## Game modes and seat invariant

Every auction has exactly 10 franchise seats and exactly 10 distinct IPL franchises.

| Mode | Human seats | AI seats |
|---|---:|---:|
| Solo | 1 | 9 |
| Hybrid | 2–9 | 8–1 |
| Multiplayer | 10 | 0 |

A room is not ready until all 10 seats have a participant. AI participants are assigned automatically to vacant seats at the configured room-lock time. Seat assignment is unique and immutable after the auction begins.

## Core loop

1. Create or join a room and select a human franchise seat.
2. Server validates the room and fills vacant seats with AI.
3. Load a versioned 2026 mini-auction ruleset and a provenance-verified player pool.
4. Present lots in the configured order.
5. Participants bid through the API; the server validates and commits each bid atomically.
6. The auctioneer clock runs from authoritative server time.
7. Each lot resolves as sold or unsold and writes an immutable result.
8. The game presents squad legality, roster quality and post-auction analysis.

## Experience principles

- Auction-first: the primary screen is the auction floor, not a dashboard.
- Legible pressure: current price, leading franchise, bid timer and purse status are always visible.
- Strategic transparency: AI decisions can be inspected after the auction and optionally through an owner-facing rationale panel.
- Fairness: identical public information and server-enforced rules for humans and AI.
- Accessibility: keyboard controls, reduced-motion support, captions and 2D fallback.
- Replayability: seeded AI behavior and versioned rules/data allow reproducible auctions.

## Non-goals for the initial playable release

- Operating a real IPL auction or representing an official IPL product.
- Real-money wagering, payments or prizes.
- LLM-controlled bids or autonomous changes to authoritative state.
- Live scraping of player statistics during an auction.
- Mega-auction mechanics unless introduced later as a separate explicit ruleset.

## Success criteria

A release candidate should support a complete seeded auction with 10 seats, legal purse and squad accounting, human/AI bidding, reconnect-safe live updates, auditable results and repeatable AI simulation. Immersive 3D is layered over a fully playable and tested 2D auction core.
