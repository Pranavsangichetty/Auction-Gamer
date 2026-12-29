"""Operator CLI for the data pipeline. Runs server-side only; there is no HTTP import endpoint.

uv run python -m app.data_import.cli fetch            # download official sources to cache
uv run python -m app.data_import.cli extract          # cached sources -> data/ipl_2026/*.csv
uv run python -m app.data_import.cli validate         # check CSVs, no database writes
uv run python -m app.data_import.cli import --dry-run # full import, then roll back
uv run python -m app.data_import.cli import           # transactional, idempotent import
uv run python -m app.data_import.cli import --season 2026  # explicit season (default 2026)
uv run python -m app.data_import.cli fetch --season 2025    # every command takes --season
uv run python -m app.data_import.cli grant-admin --email someone@example.com
"""

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CACHE = PROJECT_ROOT / "data" / "_source_cache"
DEFAULT_DATA = PROJECT_ROOT / "data" / "ipl_2026"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="data_import")
    sub = parser.add_subparsers(dest="command", required=True)
    fetch = sub.add_parser("fetch")
    fetch.add_argument("--force", action="store_true")
    extract_p = sub.add_parser("extract")
    validate_p = sub.add_parser("validate")
    imp = sub.add_parser("import")
    imp.add_argument("--dry-run", action="store_true")
    for p in (fetch, extract_p, validate_p, imp):
        p.add_argument("--season", type=int, default=2026)
    admin = sub.add_parser("grant-admin")
    admin.add_argument("--email", required=True)
    for p in (fetch, imp):
        p.add_argument("--data-dir", type=Path, default=None)
    args = parser.parse_args(argv)
    season = getattr(args, "season", 2026)
    if args.command in ("fetch", "extract", "validate") and season not in (2025, 2026):
        print(f"No pipeline for IPL {season}", file=sys.stderr)
        return 2
    data_dir = PROJECT_ROOT / "data" / f"ipl_{season}"

    if args.command == "fetch":
        from app.data_import.sources.registry import IPL_2025_SOURCES, IPL_2026_SOURCES, fetch_all

        sources = IPL_2025_SOURCES if season == 2025 else IPL_2026_SOURCES
        fetched = fetch_all(DEFAULT_CACHE, force=args.force, sources=sources)
        print(json.dumps({k: v.isoformat() for k, v in fetched.items()}, indent=2))
        return 0

    if args.command == "extract":
        from app.data_import.extract import write_csvs

        if season == 2025:
            from app.data_import.extract_2025 import extract
        else:
            from app.data_import.extract import extract

        result = extract(DEFAULT_CACHE)
        counts = write_csvs(result, data_dir)
        print(
            json.dumps(
                {
                    "written": counts,
                    "conflicts": len(result.conflicts),
                    "warnings": result.warnings,
                },
                indent=2,
            )
        )
        return 0

    if args.command == "validate":
        if season == 2025:
            from app.data_import.validators.dataset_2025 import load_dataset

            report = load_dataset(data_dir).report
        else:
            from app.data_import.validators.dataset import load_and_validate

            report = load_and_validate(data_dir)
        print(json.dumps(report.as_dict(), indent=2, default=str))
        return 0 if report.ok else 1

    if args.command == "import":
        from app.data_import.seasons import profile_for
        from app.db.session import get_session_factory

        try:
            profile = profile_for(args.season)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        run_import = profile.run_import()
        with get_session_factory()() as db:
            report = run_import(db, args.data_dir or profile.data_dir, dry_run=args.dry_run)
        print(json.dumps(report.as_dict(), indent=2, default=str))
        return 0 if report.ok else 1

    if args.command == "grant-admin":
        from sqlalchemy import func, select

        from app.db.session import get_session_factory
        from app.users.models import User

        with get_session_factory()() as db:
            user = db.scalar(select(User).where(func.lower(User.email) == args.email.lower()))
            if user is None:
                print("No such user", file=sys.stderr)
                return 1
            user.role = "admin"
            db.commit()
        print(f"Granted admin to {args.email}")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
