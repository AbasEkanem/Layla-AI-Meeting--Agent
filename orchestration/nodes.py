"""Node bodies for the hybrid graph (assembly lives in graph.py).

[code]-lane nodes own sequence, identity resolution and status; [LLM]-lane nodes
invoke an injected standalone deep-agent after projecting the per-hop payload with
payloads.build_* (which hard-raises on any forbidden field). Typed output is read
from `structured_response`, never parsed from prose.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections.abc import Mapping
from typing import Any

from langgraph.config import get_store
from langgraph.graph import END
from langgraph.types import Command, interrupt

from .payloads import (
    build_dex_payload,
    build_ivy_payload,
    build_milo_payload,
    build_vera_payload,
)
from .routing import dispatch_decision, workflow_status

_log = logging.getLogger("layla.graph")


def _as_dict(obj: Any) -> dict:
    if obj is None:
        return {}
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    if isinstance(obj, Mapping):
        return dict(obj)
    raise TypeError(f"cannot read structured result of type {type(obj)!r}")


def _structured(result: Any, *, hop: str) -> dict:
    sr = result.get("structured_response") if isinstance(result, Mapping) else None
    if sr is None:
        raise RuntimeError(
            f"{hop}: no structured_response - compile the agent with a response_format."
        )
    return _as_dict(sr)

def _payload_message(hop: str, payload: Mapping[str, Any]) -> dict:
    """Hand the projected payload to a standalone agent as its sole user turn."""
    return {"role": "user", "content": (
        f"[orchestrator:{hop}] Your input for this step is the JSON below. Follow "
        "your system prompt and return your structured result.\n\n"
        + json.dumps(payload, default=str, ensure_ascii=False))}


def subagent_node(agents, key, build_payload, apply_result):
    """Build one [LLM]-lane node: project -> invoke -> read typed result -> map."""
    async def node(state) -> dict:
        payload = build_payload(state)
        result = await agents[key].ainvoke({"messages": [_payload_message(key, payload)]})
        return apply_result(_structured(result, hop=key))
    node.__name__ = f"{key}_node"
    return node


def apply_ivy(d: dict) -> dict:
    doc_url = d.get("doc_url", "")
    if not doc_url:
        _log.error(
            "ivy: returned empty doc_url — the model did not call create_google_doc. "
            "Check that Ivy's tools are reachable and the model follows tool-call instructions. "
            "Ivy result keys: %s", list(d.keys())
        )
        raise RuntimeError(
            "step2/ivy: doc_url missing in Ivy's structured response — "
            "Ivy did not create the Google Doc. "
            "Check Google OAuth credentials and model tool-calling behaviour."
        )
    return {"action_items": {"items": d.get("action_items", [])},
            "doc_url": doc_url,
            "doc_sharing": d.get("doc_sharing", "restricted"),
            "current_step": "ivy"}


def apply_milo(d: dict) -> dict:
    ts = d.get("ticket_summary", {}) or {}
    return {"ticket_summary": ts,
            "milo_status": {"overall": d.get("milo_overall"),
                            "reason": d.get("milo_reason"),
                            "created": d.get("created", [])},
            "idempotency_keys": {"jira": {t.get("key"): t.get("url", "")
                                          for t in ts.get("tickets", []) if t.get("key")}},
            "current_step": "milo"}

def apply_dex(d: dict) -> dict:
    per = d.get("per_target", [])
    return {"dex_status": {"overall": d.get("overall"), "per_target": per},
            "idempotency_keys": {"gmail": {pt.get("target"): pt.get("url")
                                           for pt in per if pt.get("status") == "sent"}}}


def apply_vera(d: dict) -> dict:
    per = d.get("per_target", [])
    return {"vera_status": {"overall": d.get("overall"), "per_target": per},
            "idempotency_keys": {"slack": {pt.get("target"): pt.get("url")
                                           for pt in per if pt.get("status") == "sent"}}}


async def load_context(state) -> dict:
    # Seam for pre-loading operator_profile from the store; the close agent reads
    # and writes memory via get_store() at tool time.
    return {"current_step": "load_context"}


# Store namespace holding one record per thread that is parked waiting for a live
# transcript: {bot_id, meeting_url, dispatched_at, deadline}. The capture node writes
# it; the background poller (orchestration/capture_poller) reads + clears it.
PENDING_CAPTURES_NS = ("pending_captures",)


async def capture(state, config) -> Command:
    """Step 0: ensure a transcript exists, then route to Ivy.

    Three paths:
      * transcript already supplied (fixture / prerecorded) -> straight to Ivy.
      * live meeting: dispatch an Attendee bot at the conference URI, record it in the
        store's `pending_captures` registry, then `interrupt()` -- parking the run at a
        checkpoint so the HTTP connection is freed. The background poller resumes this
        thread with the finished transcript when the meeting ends (or a failure sentinel
        on timeout/fatal state); it does NOT block here for the whole meeting.
      * resume: `interrupt()` returns the poller's value -- a transcript routes to Ivy, a
        `{"__capture_failed__": reason}` sentinel ends the run FAILED.

    Idempotency across the interrupt re-run (LangGraph re-runs the node from the top on
    resume) is enforced by the registry: if a record already exists we are on the re-run
    and reuse its bot_id instead of dispatching a second bot.
    """
    if str((state.get("transcript") or {}).get("text") or "").strip():
        return Command(goto="ivy", update={"current_step": "capture"})  # transcript already supplied

    uri = (state.get("meeting_metadata") or {}).get("conference_uri")
    if not uri:
        raise RuntimeError("capture: no transcript and no conference_uri to dispatch a bot.")

    store = get_store()
    if store is None:
        raise RuntimeError("capture: live path requires the graph to be compiled with a store.")
    thread_id = (config or {}).get("configurable", {}).get("thread_id") or ""

    existing = await store.aget(PENDING_CAPTURES_NS, thread_id) if thread_id else None
    if existing is not None:
        bot_id = (existing.value or {}).get("bot_id")
    else:
        from capture import dispatch_bot
        bot_id = await asyncio.to_thread(dispatch_bot, uri)
        timeout_s = float(os.getenv("ATTENDEE_WAIT_TIMEOUT_S", "5400"))  # 90 min default
        now = time.time()
        if thread_id:
            await store.aput(
                PENDING_CAPTURES_NS, thread_id,
                {"bot_id": bot_id, "meeting_url": uri,
                 "dispatched_at": now, "deadline": now + timeout_s},
                index=False,
            )

    resumed = interrupt({"type": "capture_waiting", "bot_id": bot_id})

    if isinstance(resumed, dict) and "__capture_failed__" in resumed:
        reason = resumed.get("__capture_failed__") or "capture failed"
        return Command(goto=END, update={
            "workflow_status": "FAILED", "current_step": "capture",
            "report": f"Capture failed: {reason}"})
    if not isinstance(resumed, dict):
        return Command(goto=END, update={
            "workflow_status": "FAILED", "current_step": "capture",
            "report": "Capture failed: invalid transcript resume value."})
    # If meeting_metadata has no attendees (e.g. pasted Meet link without a matching calendar event),
    # synthesize attendees from the diarized speakers in the transcript so Ivy and downstream steps succeed.
    upd: dict = {
        "transcript": resumed,
        "idempotency_keys": {"calendar": {"bot_id": bot_id}},
        "current_step": "capture",
    }
    meta = dict(state.get("meeting_metadata") or {})
    attendees = list(meta.get("attendees") or [])
    if not attendees:
        speakers = {
            s.get("speaker_label") for s in resumed.get("segments", []) if s.get("speaker_label")
        } or {"Speaker 0"}
        for spk in sorted(speakers):
            attendees.append({
                "email": f"{spk.lower().replace(' ', '')}@meeting.local",
                "display_name": spk,
                "present": True,
            })
        meta["attendees"] = attendees
        upd["meeting_metadata"] = meta
        from capture import build_roster
        upd["roster"] = build_roster(meta)
        if not (state.get("recipients") or {}).get("to"):
            upd["recipients"] = {"to": [a["email"] for a in attendees], "bcc": []}

    return Command(goto="ivy", update=upd)

def _norm(name: str) -> str:
    return " ".join((name or "").casefold().split())


def resolve(state) -> dict:
    """Step 2b (code): map each item's untrusted owner_claim to an email via the
    roster (exact / first-name / alias); unmatched -> unassigned. Claim dies here."""
    lookup: dict[str, str] = {}
    for e in (state.get("roster") or {}).get("entries", []):
        email = e.get("email")
        if not email:
            continue
        dn = e.get("display_name", "")
        names = [dn, *(e.get("aliases") or [])]
        if dn:
            names.append(dn.split()[0])
        for n in names:
            k = _norm(n)
            if k:
                if k in lookup and lookup[k] != email:
                    _log.warning(
                        "resolve: alias collision on %r — already mapped to %s, "
                        "keeping first (ignoring %s). Check roster for duplicate names.",
                        k, lookup[k], email,
                    )
                else:
                    lookup.setdefault(k, email)
    by_item_id: dict[str, str | None] = {}
    unassigned: list[dict] = []
    for it in (state.get("action_items") or {}).get("items", []):
        iid = it.get("item_id")
        claim = (it.get("owner_claim") or "").strip()
        email = lookup.get(_norm(claim)) if claim else None
        by_item_id[iid] = email
        if email is None:
            unassigned.append({"item_id": iid, "task": it.get("task", ""),
                               "reason": "unresolved_claim" if claim else "no_owner_claim"})
    return {"owner_resolved": {"by_item_id": by_item_id},
            "unassigned_items": {"items": unassigned}, "current_step": "resolve"}

def make_dispatch(partial_go_ahead: bool | None = None):
    """Step 5 as an AUTONOMOUS router (no human approval, no interrupt).

    `routing.dispatch_decision` stays the single source of truth for whether the
    fan-out may fire: it blocks only on the structural invariants (Milo COMPLETE,
    at least one destination) and treats external distribution as pre-approved, so
    the run never waits on an operator. `Command(goto=...)` fans out to dex ∥ vera
    when the invariants hold, or falls through to close (HELD/PARTIAL) when they do
    not - in which case nothing is sent.

    Unlike the former gate, this node writes no state: it neither pauses nor asks,
    and the close node still derives the workflow status from the actual dex/vera
    results. `partial_go_ahead` may be passed at compile time (tests, headless
    callers); otherwise it is read from LAYLA_PARTIAL_DISPATCH by dispatch_decision.
    """
    async def dispatch(state) -> Command:
        appr = (state.get("operator_profile") or {}).get("approvals") or {}
        pg = appr.get("partial_go_ahead", partial_go_ahead)
        decision = dispatch_decision(state, partial_go_ahead=pg)
        if not decision["ready"]:
            _log.info("dispatch SKIP (not sent): %s", "; ".join(decision["holds"]))
            return Command(goto="close")
        return Command(goto=["dex", "vera"])
    return dispatch


def make_close(agents):
    async def close(state) -> dict:
        dex = (state.get("dex_status") or {}).get("overall")
        vera = (state.get("vera_status") or {}).get("overall")
        if dex is None and vera is None:                 # dispatch skipped: invariants unmet
            milo = (state.get("milo_status") or {}).get("overall")
            status = milo if milo in ("HELD", "FAILED", "PARTIAL") else "HELD"
            update: dict = {"workflow_status": status, "current_step": "close"}
            update["report"] = (
                f"Nothing dispatched: {status}. The fan-out invariants were not met "
                "(Milo did not COMPLETE, or there was no recipient/channel), so no "
                "email or Slack message was sent."
            )
            return update
        status = workflow_status(dex, vera)
        update = {"workflow_status": status, "current_step": "close"}
        layla = agents.get("layla")
        if layla is not None:
            msg = _payload_message("close", {
                "workflow_status": status, "ticket_summary": state.get("ticket_summary"),
                "dex_status": state.get("dex_status"), "vera_status": state.get("vera_status"),
                "unassigned_items": state.get("unassigned_items")})
            update["report"] = _close_text(await layla.ainvoke({"messages": [msg]}), status)
        else:
            update["report"] = f"workflow {status}: dex={dex}, vera={vera}"
        return update
    return close


def _close_text(result, status) -> str:
    if isinstance(result, Mapping):
        sr = result.get("structured_response")
        if sr is not None:
            d = _as_dict(sr)
            return str(d.get("report") or d)
        for m in reversed(result.get("messages") or []):
            content = getattr(m, "content", None) or (m.get("content") if isinstance(m, Mapping) else None)
            if content:
                return content
    return f"workflow {status}"
