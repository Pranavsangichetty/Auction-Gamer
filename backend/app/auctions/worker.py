"""Dedicated auction clock worker.

    uv run python -m app.auctions.worker

Production layout: API processes run with AUCTION_CLOCK_ENABLED=false and one or more workers
run this module. Workers compete for the same advisory lock as the in-process clock, so only
one closes lots at a time; the others wait as hot standbys. Closed lots write auction_events,
whose trigger notifies every API process, so connected browsers update immediately.
"""

import asyncio
import logging
import signal

from app.auctions.realtime import clock_loop
from app.core.config import get_settings
from app.core.logging import configure_logging

logger = logging.getLogger(__name__)


async def run() -> None:
    settings = get_settings()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):  # Windows event loops
            signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop.set))
    logger.info("auction clock worker started")
    await clock_loop(stop, settings.auction_clock_interval_seconds)
    logger.info("auction clock worker stopped")


def main() -> None:
    configure_logging(get_settings().log_level)
    asyncio.run(run())


if __name__ == "__main__":
    main()
