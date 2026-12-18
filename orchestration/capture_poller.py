"""Background poller that resumes capture-paused threads (the "buzzer").

The `capture` node (orchestration/nodes.py) dispatches an Attendee meeting bot and
then `interrupt()`s, parking the run at a checkpoint and freeing the HTTP connection
instead of blocking for the whole meeting. This poller is the other half: it runs as
a task off the FastAPI lifespan, and on each tick walks the `pending_captures` store
registry, checks each bot with Attendee, and when the transcript is complete resumes
that thread with it (so the pipeline continues headlessly), telling the bot to leave.
On a fatal bot state or past the deadline it ejects the bot and ends the run FAILED.

No webhooks / public endpoint: it reuses the same polling primitives the blocking
path used (`get_bot` / `fetch_transcript` / `leave_bot`), and resumes the in-process
compiled graph (`app.state.graph`) directly, the same object `/run` drives.
"""

from __future__ import annotations

import asyncio
import logging
import time

from langgraph.types import Command

from orchestration.nodes import PENDING_CAPTURES_NS

_log = logging.getLogger("layla.capture_poller")

# Attendee bot states that mean the bot can never finish (capture/_attendee.py:52).
_FATAL_STATES = {"fatal_error"}
_TRANSCRIPTION_COMPLETE = "complete"
_ENDED_STATES = {"ended", "post_processing"}


def _config(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id, "user_id": "operator"}}


def _parked_at_capture(snap) -> bool:
    """True when the thread is interrupted and will re-enter `capture` on resume."""
    return "capture" in (getattr(snap, "next", None) or ())


def _leave_quietly(bot_id: str) -> None:
    from capture import leave_bot
    try:
        leave_bot(bot_id)
    except Exception as exc:  # noqa: BLE001 - teardown is best-effort
        if "state ended" in str(exc):
            _log.info("capture_poller: bot %s had already left/ended", bot_id)
        else:
            _log.warning("capture_poller: leave_bot failed for %s: %s", bot_id, exc)


async def _fail(graph, store, thread_id: str, bot_id: str | None, reason: str) -> None:
    """Eject the bot and resume the thread with a failure sentinel so it ends FAILED."""
    if bot_id:
        await asyncio.to_thread(_leave_quietly, bot_id)
    try:
        await graph.ainvoke(Command(resume={"__capture_failed__": reason}), _config(thread_id))
    except Exception:  # noqa: BLE001 - surface via logs; still clear the record below
        _log.exception("capture_poller: failed to resume-fail thread %s", thread_id)
    await store.adelete(PENDING_CAPTURES_NS, thread_id)
    _log.info("capture_poller: thread %s failed (%s)", thread_id, reason)


async def poll_thread(graph, store, thread_id: str, rec: dict, *, max_transcript_retries: int = 1) -> bool:
    """Check a single thread's bot and resume the pipeline if capture has completed.
    Returns True if the thread was completed or failed, False if still in-flight."""
    from capture import AttendeeError, fetch_transcript, get_bot

    now = time.time()
    bot_id = rec.get("bot_id")
    deadline = rec.get("deadline", 0) or 0

    snap = await graph.aget_state(_config(thread_id))
    if not _parked_at_capture(snap):
        await store.adelete(PENDING_CAPTURES_NS, thread_id)
        return True
    if not bot_id:
        await _fail(graph, store, thread_id, None, "no bot id recorded")
        return True

    try:
        bot = await asyncio.to_thread(get_bot, bot_id)
    except AttendeeError as e:
        if now > deadline:
            await _fail(graph, store, thread_id, bot_id, f"attendee error: {e}")
            return True
        return False

    state = bot.get("state", "")
    tstate = bot.get("transcription_state", "")

    # Transcription ready OR meeting ended (with transcript available)
    if tstate == _TRANSCRIPTION_COMPLETE or state in _ENDED_STATES:
        transcript = await asyncio.to_thread(fetch_transcript, bot_id)
        if transcript.get("text") or tstate == _TRANSCRIPTION_COMPLETE or max_transcript_retries <= 0:
            await graph.ainvoke(Command(resume=transcript), _config(thread_id))
            await asyncio.to_thread(_leave_quietly, bot_id)
            await store.adelete(PENDING_CAPTURES_NS, thread_id)
            _log.info("capture_poller: resumed thread %s with transcript (bot %s, state=%s, tstate=%s)",
                      thread_id, bot_id, state, tstate)
            return True
        # If ended but transcript text not yet ready, give it another short moment on next check
        return False
    elif state in _FATAL_STATES:
        await _fail(graph, store, thread_id, bot_id, f"bot reached fatal state '{state}'")
        return True
    elif now > deadline:
        await _fail(graph, store, thread_id, bot_id, "timed out waiting for transcript")
        return True
    return False


async def poll_once(graph, store) -> None:
    """One sweep over the pending-captures registry."""
    records = await store.asearch(PENDING_CAPTURES_NS, limit=1000)
    for item in records:
        try:
            await poll_thread(graph, store, item.key, item.value or {})
        except Exception:  # noqa: BLE001 - never let one record kill the sweep
            _log.exception("capture_poller: error handling thread %s", item.key)


async def run_poller(graph, store, *, interval_s: float = 60.0) -> None:
    """Run `poll_once` forever on an interval. Cancel the task to stop (the FastAPI
    lifespan does this on shutdown)."""
    _log.info("capture_poller: started (interval=%ss)", interval_s)
    try:
        while True:
            try:
                await poll_once(graph, store)
            except Exception:  # noqa: BLE001 - a tick failure must not kill the loop
                _log.exception("capture_poller: tick failed")
            await asyncio.sleep(interval_s)
    except asyncio.CancelledError:
        _log.info("capture_poller: stopped")
        raise
