"""Launcher script for FastAPI backend on Windows/Linux.

On Python 3.14+ Windows, uvicorn defaults to a ProactorEventLoop which
psycopg-async (the async Postgres checkpointer) cannot use. All deprecated
policy-setting APIs are removed in Python 3.16.

The correct fix: run uvicorn via asyncio.run() with a SelectorEventLoop
loop_factory, which is what psycopg itself recommends.
"""
import asyncio
import logging
import selectors
import uvicorn


def _selector_loop():
    """Return a SelectorEventLoop — compatible with psycopg-async on all platforms."""
    return asyncio.SelectorEventLoop(selectors.SelectSelector())


if __name__ == "__main__":
    # Surface the app's own `layla.*` INFO logs (bot dispatch, gate holds, poller
    # resumes, bot leave) alongside uvicorn's access log. Without a root handler
    # these propagate to Python's last-resort handler, which emits WARNING+ only.
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = uvicorn.Config("server:app", host="127.0.0.1", port=8000, loop="none")
    server_instance = uvicorn.Server(cfg)
    asyncio.run(server_instance.serve(), loop_factory=_selector_loop)
