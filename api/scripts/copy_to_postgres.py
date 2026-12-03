"""One-time copy of a local SQLite database into an empty Postgres (Supabase, Neon, ...) database.

Usage (PowerShell, from the api folder, venv active):
    $env:TARGET_DATABASE_URL = "<Postgres connection string>"   # never paste this into chat
    alembic upgrade head                                     # run once against the target first:
                                                             #   $env:DATABASE_URL = $env:TARGET_DATABASE_URL
    python -m scripts.copy_to_postgres --source sqlite:///./fundly.db

It refuses to run if any target table already has rows (apart from the sample
rows that migrations add to `campaigns` and `calendar_entries`, which are replaced), copies in foreign-key
order, and checks the row counts at the end. It never prints connection strings.
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import timezone

from sqlalchemy import DateTime, create_engine, func, inspect, insert, select
from sqlalchemy.engine import Engine

from app.database import create_database_engine
from app.db_models import Base

BATCH = 500
# Migrations pre-fill these with the demo sample rows; the copy replaces them with the source's rows.
SEEDED_TABLES = {"campaigns", "calendar_entries"}


class CopyError(Exception):
    pass


def _aware(row: dict, datetime_columns: list[str]) -> dict:
    for name in datetime_columns:
        value = row.get(name)
        if value is not None and value.tzinfo is None:
            row[name] = value.replace(tzinfo=timezone.utc)  # SQLite stores UTC without a zone
    return row


def copy_database(source: Engine, target: Engine, out=print) -> dict[str, int]:
    source_tables = set(inspect(source).get_table_names())
    target_tables = set(inspect(target).get_table_names())
    missing = [t.name for t in Base.metadata.sorted_tables if t.name not in target_tables]
    if missing:
        raise CopyError("The target is missing tables (" + ", ".join(missing) + "). Run `alembic upgrade head` against it first.")
    with target.connect() as connection:
        for table in Base.metadata.sorted_tables:
            if table.name in SEEDED_TABLES:
                continue
            if connection.execute(select(func.count()).select_from(table)).scalar_one() > 0:
                raise CopyError(f"The target table '{table.name}' already has rows. Copy only into an empty database.")
    with target.begin() as connection:  # only the migration's sample rows are removed, after the checks above
        for table in reversed(Base.metadata.sorted_tables):
            if table.name in SEEDED_TABLES:
                connection.execute(table.delete())

    counts: dict[str, int] = {}
    for table in Base.metadata.sorted_tables:
        if table.name not in source_tables:
            counts[table.name] = 0
            continue
        datetime_columns = [c.name for c in table.columns if isinstance(c.type, DateTime)]
        copied = 0
        with source.connect() as read, target.begin() as write:
            result = read.execute(select(table)).mappings()
            while True:
                rows = [_aware(dict(r), datetime_columns) for r in result.fetchmany(BATCH)]
                if not rows:
                    break
                write.execute(insert(table), rows)
                copied += len(rows)
        counts[table.name] = copied
        out(f"{table.name}: {copied} rows")

    with source.connect() as read, target.connect() as check:
        for table in Base.metadata.sorted_tables:
            if table.name not in source_tables:
                continue
            expected = read.execute(select(func.count()).select_from(table)).scalar_one()
            actual = check.execute(select(func.count()).select_from(table)).scalar_one()
            if expected != actual:
                raise CopyError(f"Row count mismatch in '{table.name}': {expected} source, {actual} target.")
    out("All row counts match.")
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", default="sqlite:///./fundly.db", help="source database URL (default: the local SQLite file)")
    args = parser.parse_args()
    target_url = os.getenv("TARGET_DATABASE_URL", "").strip()
    if not target_url:
        print("Set TARGET_DATABASE_URL to the Postgres connection string first.", file=sys.stderr)
        return 2
    try:
        copy_database(create_database_engine(args.source), create_database_engine(_normalise(target_url)))
    except CopyError as error:
        print(f"Stopped: {error}", file=sys.stderr)
        return 1
    except Exception as error:  # never echo the driver message: it can contain the connection string
        print(f"Copy failed ({type(error).__name__}). Check the connection string and try again.", file=sys.stderr)
        return 1
    return 0


def _normalise(url: str) -> str:
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url.removeprefix("postgres://")
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url.removeprefix("postgresql://")
    return url


if __name__ == "__main__":
    raise SystemExit(main())
