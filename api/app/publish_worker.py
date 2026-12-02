"""Run due publishing on a timer: `python -m app.publish_worker` (or `--once`).

Dry-run only for now. Stop it with Ctrl+C. The same pause switch as the dashboard applies.
"""

from __future__ import annotations

import argparse
import sys
import time

from app.database import SessionFactory
from app.services.publisher import LivePublishingUnavailable, PublishService


def run_once(service: PublishService | None = None) -> int:
    service = service or PublishService()
    with SessionFactory() as session:
        result = service.run_due(session)
    if result.paused:
        print("Publishing is paused; nothing processed.")
    else:
        print(f"[{result.mode}] processed {result.processed} due entr{'y' if result.processed == 1 else 'ies'}.")
        for item in result.items:
            print(f"  - {item.status}: {item.calendar_entry_id}" + (f" ({item.reason})" if item.reason else ""))
    return result.processed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run due X publishing (dry run only).")
    parser.add_argument("--once", action="store_true", help="Run a single pass and exit.")
    parser.add_argument("--interval", type=int, default=60, help="Seconds between passes (default 60).")
    args = parser.parse_args(argv)
    try:
        if args.once:
            run_once()
            return 0
        print(f"Publish worker running every {args.interval}s (Ctrl+C to stop).")
        while True:
            run_once()
            time.sleep(max(args.interval, 5))
    except LivePublishingUnavailable:
        print("X_PUBLISH_MODE is set to live, which is not available yet. Use dry_run.", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Stopped.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
