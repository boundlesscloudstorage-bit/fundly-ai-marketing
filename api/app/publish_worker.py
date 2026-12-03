"""Run due publishing on a timer: `python -m app.publish_worker` (or `--once`).

Dry run unless X_PUBLISH_MODE=live (then scheduled posting must also be armed in the app). Stop it with Ctrl+C. The same pause switch as the dashboard applies.
"""

from __future__ import annotations

import argparse
import sys
import time

from app.database import SessionFactory
from app.config import load_x_settings
from app.services.publisher import LiveNotArmed, LivePublishingUnavailable, PublishService
from app.services.x_connection import XConnectionService
from app.services.x_poster import build_live_poster_factory


def run_once(service: PublishService | None = None) -> int:
    service = service or PublishService(
        live_poster_factory=build_live_poster_factory(SessionFactory, XConnectionService(load_x_settings()))
    )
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
        print("X_PUBLISH_MODE is set to live, but live posting is not set up. Use dry_run.", file=sys.stderr)
        return 2
    except LiveNotArmed:
        print("Scheduled live posting is off. Post one entry with Post now, then arm it in the app.", file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        print("Stopped.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
