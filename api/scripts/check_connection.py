"""Check that TARGET_DATABASE_URL works, without printing it. Lists how many tables the database already has.

    $env:TARGET_DATABASE_URL = "<Supabase session pooler string>"
    python -m scripts.check_connection
"""

from __future__ import annotations

import os
import sys

from sqlalchemy import create_engine, inspect, text

from scripts.copy_to_postgres import _normalise


def main() -> int:
    url = os.getenv("TARGET_DATABASE_URL", "").strip()
    if not url:
        print("Set TARGET_DATABASE_URL first.", file=sys.stderr)
        return 2
    try:
        engine = create_engine(_normalise(url), pool_pre_ping=True, connect_args={"connect_timeout": 15})
        with engine.connect() as connection:
            connection.execute(text("select 1"))
            tables = sorted(inspect(engine).get_table_names())
    except Exception as error:  # never echo the driver message: it can contain the connection string
        print(f"Could not connect ({type(error).__name__}). Check the string, the password and that it is the Session pooler.", file=sys.stderr)
        return 1
    print(f"Connected. The database has {len(tables)} tables" + (": " + ", ".join(tables) if tables else " (empty)."))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
