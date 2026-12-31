"""Snowflake analytics extension (Phase 11A).

Snowflake is an analytical copy only. PostgreSQL stays authoritative, and nothing in the game
imports this package: auctions, bidding, CFAI and tournaments run the same whether Snowflake is
configured, unreachable or absent. Everything here is read-only against PostgreSQL.
"""
