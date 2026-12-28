# IPL 2026 Data Templates

These are **header-only CSV templates**. No player names, player statistics, franchise purse values, auction prices or outcomes are included.

## Files

- `players_template.csv`: canonical player identity and role fields.
- `franchises_template.csv`: franchise identity and source metadata.
- `player_statistics_template.csv`: season-specific performance metrics.

## Required process

Keep raw source files immutable. Record source URL, retrieval timestamp, publisher and checksum. Import into staging, validate, resolve identity conflicts and obtain human approval before promoting a dataset version. Preserve missing values as blank/NULL with a status field. Never convert unknown values to zero.

Use ISO dates and UTC timestamps. Currency must be decimal text with an explicit currency/unit field. Use controlled enumerations documented by the importer. See `docs/IPL_2026_DATA.md`.
