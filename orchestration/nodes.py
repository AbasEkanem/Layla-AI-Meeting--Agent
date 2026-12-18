"""Node bodies for the hybrid graph (assembly lives in graph.py).

Step 5 is compose -> approve -> deliver: Dex and Vera only PREPARE drafts and
messages; prepare_outbox / approval / deliver are code nodes, and nothing leaves
the building unless the operator approved that exact item (see outbox.py).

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
from . import outbox
from .routing import dispatch_decision, required_doc_sharing, workflow_status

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
    """Compose result only: Dex drafted (never sent). The drafts go to the outbox
    for operator approval; nothing here is a delivery status yet."""
    drafts = [dict(x) for x in d.get("drafts", []) if (x or {}).get("draft_id")]
    per = [{**pt, "status": "failed"} for pt in d.get("per_target", [])]
    per += [{"target": x.get("to", ""), "status": "drafted", "url": None, "error": None}
            for x in drafts]
    overall = "DRAFT" if drafts else "FAILED"
    return {"email_drafts": drafts, "dex_status": {"overall": overall, "per_target": per}}


def apply_vera(d: dict) -> dict:
    """Compose result only: Vera composed messages (never posted)."""
    msgs = [dict(m) for m in d.get("messages", []) if (m or {}).get("target")]
    per = [{**pt, "status": "failed"} for pt in d.get("per_target", [])]
    per += [{"target": m["target"], "status": "ready", "url": None, "error": None}
            for m in msgs]
    overall = "READY" if msgs else "FAILED"
    return {"slack_messages": msgs, "vera_status": {"overall": overall, "per_target": per}}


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
    # No calendar match (e.g. a pasted Meet link with no event): Ivy still needs an
    # attendee list, so record the diarized speakers as attendees - but WITHOUT an
    # email. A made-up address would let resolve() assign tickets to it and Dex
    # email it; with no email every owner stays unassigned and no recipient is
    # invented (dispatch then holds on empty recipients: nothing is sent).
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
        attendees = [{"display_name": spk, "email": None, "present": True}
                     for spk in sorted(speakers)]
        meta["attendees"] = attendees
        upd["meeting_metadata"] = meta
        from capture import build_roster
        upd["roster"] = build_roster(meta)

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
    """Step 5 router: may Dex || Vera start COMPOSING?

    `routing.dispatch_decision` is the single source of truth: it blocks on the
    structural invariants (Milo COMPLETE, destinations present). This node never
    pauses - nothing is sent here. Dex and Vera only compose; the operator
    approves each item at the `approval` node before code delivers it. When the
    invariants fail it falls through to close (HELD/PARTIAL) and nothing is drafted.
    `partial_go_ahead` may be passed at compile time (tests, headless callers);
    otherwise it is read from LAYLA_PARTIAL_DISPATCH by dispatch_decision.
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


# -- Step 5b/c: operator approval + code-owned delivery ------------------------
# Store namespace prefix for the per-thread delivery ledger: one record per item
# the instant it is sent, so a crash between a send and the node's checkpoint can
# never cause a second send on resume (the node's own state write would be lost).
DELIVERED_NS = "delivered"


def make_prepare_outbox(transport):
    """Code node: build the approval list from Dex's drafts + Vera's messages.
    Email previews are re-read from Gmail (never the model's report); anything not
    addressed to a confirmed destination is blocked here."""
    async def prepare_outbox(state) -> dict:
        items = await asyncio.to_thread(outbox.build_outbox_items, state, transport)
        sharing = required_doc_sharing(
            state.get("recipients"), state.get("channels"),
            (state.get("meeting_metadata") or {}).get("organiser_email"))
        return {"outbox": {"items": items,
                           "doc_url": state.get("doc_url", ""),
                           "doc_sharing": state.get("doc_sharing", "restricted"),
                           "required_doc_sharing": sharing["level"]},
                "current_step": "prepare_outbox"}
    return prepare_outbox


async def approval(state) -> dict:
    """Code node: PAUSE for the operator to approve each email / Slack message.

    Nothing is sent unless the operator explicitly lists its id under `approved`
    when resuming (Command(resume={"approved": [...]})). A malformed or empty
    answer rejects everything. With nothing approvable (no items, or all blocked)
    there is nothing to ask, so the run continues without pausing."""
    box = state.get("outbox") or {}
    items = box.get("items") or []
    if not outbox.approvable_ids(items):
        return {"approvals": {"approved": [], "rejected": []}, "current_step": "approval"}
    decision = interrupt({
        "type": "approval_required",
        "items": items,
        "doc_url": box.get("doc_url", ""),
        "doc_sharing": box.get("doc_sharing", "restricted"),
        "required_doc_sharing": box.get("required_doc_sharing", "restricted"),
    })
    return {"approvals": outbox.normalise_decision(decision, items), "current_step": "approval"}


def make_deliver(transport):
    """Code node: send ONLY the approved items, then compute the final Dex/Vera
    statuses. Each success is written to the durable ledger (store) before moving
    on, and an item already in the ledger or in idempotency_keys is never resent."""
    async def deliver(state, config) -> dict:
        items = {i["id"]: i for i in (state.get("outbox") or {}).get("items") or []}
        approved = list((state.get("approvals") or {}).get("approved") or [])
        rejected = set((state.get("approvals") or {}).get("rejected") or [])
        idem = state.get("idempotency_keys") or {}
        thread_id = ((config or {}).get("configurable") or {}).get("thread_id") or ""
        store = get_store() if thread_id else None
        ns = (DELIVERED_NS, thread_id)

        sent_keys: dict[str, dict] = {"gmail": {}, "slack": {}}
        results: dict[str, dict] = {}
        for item_id in approved:
            item = items.get(item_id)
            if not item or item.get("blocked_reason"):
                continue                       # never deliver a blocked/unknown item
            idem_ns = "gmail" if item["kind"] == "email" else "slack"
            prior = (idem.get(idem_ns) or {}).get(item_id)
            if prior is None and store is not None:
                rec = await store.aget(ns, item_id)
                prior = (rec.value or {}).get("ref") if rec else None
            if prior is not None:
                results[item_id] = {"status": "sent", "url": prior}
                sent_keys[idem_ns][item_id] = prior
                continue
            try:
                if item["kind"] == "email":
                    ref = await asyncio.to_thread(transport.send_email, item["draft_id"])
                else:
                    ref = await asyncio.to_thread(transport.post_slack, item)
            except Exception as exc:  # noqa: BLE001 - record, never retry blindly
                _log.warning("deliver: %s failed: %s", item_id, exc)
                results[item_id] = {"status": "failed", "error": str(exc)}
                continue
            ref = ref or "sent"
            if store is not None:
                await store.aput(ns, item_id, {"ref": ref}, index=False)
            results[item_id] = {"status": "sent", "url": ref}
            sent_keys[idem_ns][item_id] = ref

        def channel(kind: str, none_approved: str, compose_status: dict | None) -> dict:
            per: list[dict] = [pt for pt in (compose_status or {}).get("per_target") or []
                               if pt.get("status") == "failed"]
            outcomes: list[str] = []
            for item in items.values():
                if item["kind"] != kind:
                    continue
                row = {"target": item.get("target", ""), "url": None, "error": None}
                if item.get("blocked_reason"):
                    row.update(status="blocked", error=item["blocked_reason"])
                elif item["id"] in results:
                    r = results[item["id"]]
                    row.update(status=r["status"], url=r.get("url"), error=r.get("error"))
                    outcomes.append(r["status"])
                elif item["id"] in rejected or item["id"] not in approved:
                    row.update(status="rejected")
                per.append(row)
            if not outcomes and (compose_status or {}).get("overall") == "FAILED":
                overall = "FAILED"
            else:
                overall = outbox.channel_status(outcomes, none_approved=none_approved)
            return {"overall": overall, "per_target": per}

        return {
            "dex_status": channel("email", "DRAFT", state.get("dex_status")),
            "vera_status": channel("slack", "SKIPPED", state.get("vera_status")),
            "idempotency_keys": {k: v for k, v in sent_keys.items() if v},
            "current_step": "deliver",
        }
    return deliver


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
                "approvals": state.get("approvals"),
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
