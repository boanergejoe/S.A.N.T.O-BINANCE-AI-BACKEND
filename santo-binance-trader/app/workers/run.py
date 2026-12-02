"""Worker service entrypoint: python -m app.workers.run"""
from __future__ import annotations

import asyncio
import signal

from app.core.logging import configure_logging, logger
from app.core.security import utcnow
from app.workers.market_worker import market_worker
from app.workers.monitoring_worker import monitoring_worker
from app.workers.trading_worker import trading_worker


async def run_embedded() -> list[asyncio.Task]:
    """Optional embedded workers for local development only (never enabled in production)."""
    return [asyncio.create_task(trading_worker.run()),
            asyncio.create_task(market_worker.run()),
            asyncio.create_task(monitoring_worker.run())]


async def main() -> None:
    configure_logging()
    logger.info("S.A.N.T.O worker service starting at %s", utcnow().isoformat())
    tasks = [asyncio.create_task(trading_worker.run()),
             asyncio.create_task(market_worker.run()),
             asyncio.create_task(monitoring_worker.run())]
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass
    try:
        await stop.wait()
    finally:
        await trading_worker.stop()
        await monitoring_worker.stop()
        await market_stream_stop()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def market_stream_stop() -> None:
    from app.exchange.market_stream import market_stream
    await market_stream.stop()


if __name__ == "__main__":
    asyncio.run(main())
