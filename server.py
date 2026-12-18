"""FastAPI serving layer for the Layla operator console.

The empty repo-root `fastapi.py` used to shadow the framework on `import fastapi`;
this module replaces it. It owns graph persistence for the whole PROCESS (a
lifespan opens the async checkpointer + store ONCE and compiles the graph onto
`app.state`).

One SSE endpoint, POST /run:
  * phase=start  — streams the graph from the seed fixture (or a live-meeting join)
    until it PAUSES at the approval interrupt: Dex and Vera have only composed
    (Gmail drafts, Slack messages) and nothing has been sent. The stream emits an
    `approval_required` event listing every outgoing item.
  * phase=resume — carries the operator's per-item decision ({approved: [ids]});
    the graph's `deliver` node sends ONLY those items, then the run closes.
A live meeting also pauses at the capture interrupt; the background poller resumes
that thread on its own and the console follows it via GET /status (which reports
`awaiting_approval` once the run reaches the approval pause).

Two read-only endpoints serve the console's transcript history: GET /runs lists
past threads from the checkpointer, GET /transcript returns one thread's transcript.

Graph stream chunks are translated into the exact RunEvent shapes the Next.js
console consumes (frontend/src/lib/types.ts), so no React code changes.

Security: this server has NO user auth of its own. It binds to localhost and
every protected route sits behind an internal shared-secret header; the Next.js
proxy (which enforces the operator session) is the only caller and the browser
never reaches here directly. Run it as, e.g.:

    uvicorn server:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

# TLS trust: verify HTTPS against the OS certificate store, not just certifi.
# On machines where antivirus or corporate software intercepts TLS and re-signs
# it with a private root (e.g. Avast "Web/Mail Shield Root"), that root lives in
# the Windows store but NOT in certifi's bundle, so requests/httpx would reject
# every outbound call (Attendee, Groq, Google, Jira, Slack). truststore makes
# Python's SSL honor the OS store where that root is installed. Injected before
# any networking import so every client picks it up. No-op if truststore absent.
try:
    import truststore as _truststore
    _truststore.inject_into_ssl()
except Exception:  # pragma: no cover - best-effort; falls back to certifi
    pass

import asyncio
import hmac
import json
import logging
import os
import selectors
import sys
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from langgraph.types import Command
from sse_starlette import EventSourceResponse
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, SystemMessage

from chat_router import ROUTE_CHAT, route_intent
from chat_tools import warm_retriever
from orchestration.graph import build_graph
from orchestration.nodes import PENDING_CAPTURES_NS
from orchestration.persistence import open_checkpointer, open_store
from orchestration.capture_poller import poll_thread, run_poller
from capture import leave_bot
from loadenv import load_env
from LAYLA import DEFAULT_MODEL, build_agents, build_layla, layla_direct_prompt, resolve_model

_log = logging.getLogger("layla.server")

# Windows / Python 3.14+: psycopg-async requires a SelectorEventLoop.
# Policy-based approaches are deprecated (removed in Python 3.16).
# The fix is applied in the __main__ / run_server.py entrypoints by
# running uvicorn with a SelectorEventLoop loop_factory.

# -- Auth: internal shared-secret header ---------------------------------------
async def require_secret(x_internal_secret: str | None = Header(default=None)) -> None:
    """Gate every protected route behind LAYLA_INTERNAL_SECRET. The Next.js proxy
    sends it on the operator's behalf; a browser hitting this port directly (with
    no secret) gets 401 and never reaches the graph."""
    expected = os.getenv("LAYLA_INTERNAL_SECRET", "")
    if not expected:
        raise HTTPException(status_code=503, detail="LAYLA_INTERNAL_SECRET not configured")
    if not x_internal_secret or not hmac.compare_digest(x_internal_secret, expected):
        raise HTTPException(status_code=401, detail="bad or missing internal secret")


# -- Seed fixture --------------------------------------------------------------
def seed_state() -> dict:
    """One canned initial LaylaState — the mock's Northwind × Acme meeting — that
    satisfies every payload hard-requirement so no node crashes: a finished
    transcript (so `capture` is a no-op), attendees + organiser, a roster mapping
    the spoken owner_claims to emails, and recipients + channels INCLUDING the
    external `liaison@acme.co` so the gate genuinely holds on external approval
    and the operator's toggle changes the outcome."""
    return {
        "meeting_metadata": {
            "title": "Northwind × Acme — Q3 integration kickoff",
            "organiser_email": "priya@northwind.io",
            "attendees": [
                {"display_name": "Priya Shah", "email": "priya@northwind.io", "present": True},
                {"display_name": "Sam Rivera", "email": "sam@northwind.io", "present": True},
                {"display_name": "Jordan Lee", "email": "jordan@northwind.io", "present": True},
                {"display_name": "Acme Liaison", "email": "liaison@acme.co", "present": True},
            ],
        },
        "transcript": {
            "source": "deepgram",
            "text": (
                "Priya: Welcome everyone to the Q3 integration kickoff with Acme. "
                "Sam, can you ship the OAuth callback fix to staging by Friday? It's "
                "blocking the Acme pilot. Sam: Yes, I'll take it. Priya: I'll send Acme "
                "the revised data-processing addendum by end of week. Jordan: I'll spike "
                "Deepgram vs Whisper latency for live captions. Priya: And someone should "
                "confirm the pilot success metrics with the Acme team before next standup."
            ),
            "segments": [
                {"segment_id": "seg-014", "speaker_label": "Priya", "text": "ship the OAuth callback fix"},
                {"segment_id": "seg-041", "speaker_label": "Priya", "text": "send Acme the addendum"},
                {"segment_id": "seg-066", "speaker_label": "Jordan", "text": "spike Deepgram vs Whisper"},
                {"segment_id": "seg-088", "speaker_label": "Priya", "text": "confirm pilot success metrics"},
            ],
        },
        "roster": {
            "source": "calendar_invite",
            "entries": [
                {"display_name": "Priya Shah", "email": "priya@northwind.io", "aliases": ["Priya"]},
                {"display_name": "Sam Rivera", "email": "sam@northwind.io", "aliases": ["Sam"]},
                {"display_name": "Jordan Lee", "email": "jordan@northwind.io", "aliases": ["Jordan"]},
            ],
        },
        # A destination MUST be confirmed, never inferred: the gate holds on empty
        # recipients/channels. `liaison@acme.co` is external to northwind.io, so the
        # gate also holds on external approval until the operator toggles it.
        "recipients": {
            "to": ["priya@northwind.io", "sam@northwind.io", "jordan@northwind.io", "liaison@acme.co"],
            "bcc": [],
        },
        "channels": [
            {"target": "#northwind-acme", "kind": "channel"},
            {"target": "@priya", "kind": "dm"},
        ],
        "operator_profile": {},
    }


# -- Live standup join (paste-link) --------------------------------------------
# The demo Run seeds seed_state() (a finished fixture transcript, so capture is a
# no-op). A REAL standup join instead seeds NO transcript + a conference_uri, so
# the capture node dispatches the Attendee bot to the pasted link and blocks on
# the live transcript before the graph routes the outcome deterministically.
def _standup_channels() -> list[dict]:
    """Slack targets for a live standup, from LAYLA_STANDUP_CHANNELS (comma-
    separated, e.g. '#standup,@lead'): a leading '@' is a DM, else a channel.
    Empty/unset → no channels, which makes the gate hold on channels — nothing
    is distributed until targets are configured (a safe default, documented)."""
    out: list[dict] = []
    for tok in os.getenv("LAYLA_STANDUP_CHANNELS", "").split(","):
        target = tok.strip()
        if target:
            out.append({"target": target, "kind": "dm" if target.startswith("@") else "channel"})
    return out


def _recipients_from_attendees(attendees: list[dict]) -> list[str]:
    """Email recipients for the recap: the invitee emails, de-duplicated, order
    preserved. External addresses (domain != organiser) later trip the gate's
    external-approval hold — this only assembles the list, it never sends."""
    seen: set[str] = set()
    out: list[str] = []
    for a in attendees or []:
        email = a.get("email")
        if email and email not in seen:
            seen.add(email)
            out.append(email)
    return out


def standup_state(meeting_url: str) -> dict:
    """Initial LaylaState for joining a REAL meeting from a pasted link.

    Mirrors seed_state() but with NO transcript — an empty transcript is what
    makes the capture node dispatch the Attendee bot to `meeting_url` and block
    on the live transcript (orchestration.nodes.capture) — and with metadata /
    roster / recipients built from a best-effort calendar match rather than the
    demo fixture. Recipients derive from the invitee emails (external ones trip
    the external-approval gate); channels come from LAYLA_STANDUP_CHANNELS (empty
    → the gate holds on channels and nothing is distributed).

    A run with no calendar match still joins and captures, but has no attendees,
    so Ivy aborts — surfaced to the operator as an `error` event, not a misroute.
    """
    from capture import build_pre_session_metadata, build_roster

    meta = build_pre_session_metadata(meeting_url)
    return {
        "meeting_metadata": meta,
        "roster": build_roster(meta),
        "recipients": {"to": _recipients_from_attendees(meta.get("attendees", [])), "bcc": []},
        "channels": _standup_channels(),
        "operator_profile": {},
    }
# Registered node keys -> the console's StepId. `load_context` has no console
# step; `dex` and `vera` both fold into the single "fanout" step.
_STEP_OF = {
    "capture": "capture",
    "ivy": "ivy",
    "resolve": "resolve",
    "milo": "milo",
    "dispatch": "dispatch",
    "dex": "fanout",
    "vera": "fanout",
    "prepare_outbox": "approval",
    "approval": "approval",
    "deliver": "deliver",
    "close": "close",
}

async def stream_run(graph, inp, config):
    """Drive one `astream` pass and yield RunEvent dicts (the frontend's union).

    Called for a start pass and again for each resume pass. Node task-starts become
    `step`/active, node updates become the typed data event + `step`/done, and a
    completed run ends with `done`. Interrupts end the pass without `done`:
      * capture  -> `step capture waiting` + `capture_waiting` (the background
        poller resumes the run when the meeting ends);
      * approval -> `step approval waiting` + `approval_required` with every
        outgoing item (nothing has been sent; POST /run phase=resume continues).
    Any exception is surfaced as an `error` event rather than tearing the stream
    down uncaught."""
    dispatch_done = False  # emitted dispatch/done once the router has run
    awaiting = False       # the run paused at the live-capture interrupt; do not emit `done`
    final_status = None
    try:
        async for mode, data in graph.astream(inp, config, stream_mode=["updates", "tasks"]):
            if mode == "tasks":
                if "result" in data:          # task RESULT payload — ignore, updates carry data
                    continue
                name = data.get("name")        # task START payload {id,name,input,triggers}
                if name in ("dex", "vera", "close") and not dispatch_done:
                    dispatch_done = True       # the router ran; close it out in the stepper
                    yield {"type": "step", "step": "dispatch", "status": "done"}
                step = _STEP_OF.get(name)
                if step:
                    yield {"type": "step", "step": step, "status": "active"}
                continue

            # mode == "updates"
            if "__interrupt__" in data:
                intr = data["__interrupt__"][0].value
                awaiting = True
                if isinstance(intr, dict) and intr.get("type") == "approval_required":
                    # Dex ∥ Vera composed; NOTHING has been sent. The operator
                    # approves item by item, then POST /run phase=resume delivers.
                    yield {"type": "step", "step": "approval", "status": "waiting"}
                    yield {**intr, "type": "approval_required"}
                    continue
                # The capture node interrupts on a LIVE meeting: the bot has been
                # dispatched and the run is parked until the background poller resumes
                # it with the transcript.
                bot_id = intr.get("bot_id") if isinstance(intr, dict) else None
                yield {"type": "step", "step": "capture", "status": "waiting"}
                yield {"type": "capture_waiting", "bot_id": bot_id}
                continue

            for node, upd in data.items():
                if not isinstance(upd, dict):
                    continue
                if node == "ivy":
                    yield {
                        "type": "ivy",
                        "doc_url": upd.get("doc_url", ""),
                        "doc_sharing": upd.get("doc_sharing", "restricted"),
                        "action_items": (upd.get("action_items") or {}).get("items", []),
                    }
                elif node == "milo":
                    yield {
                        "type": "milo",
                        "ticket_summary": upd.get("ticket_summary", {}),
                        "milo_overall": (upd.get("milo_status") or {}).get("overall"),
                    }
                elif node == "dex":            # compose result: drafts, nothing sent
                    yield {"type": "dex", "result": upd.get("dex_status", {})}
                elif node == "vera":           # compose result: messages, nothing posted
                    yield {"type": "vera", "result": upd.get("vera_status", {})}
                elif node == "approval":
                    yield {"type": "approval_decided", **(upd.get("approvals") or {})}
                elif node == "deliver":        # final delivery statuses
                    yield {"type": "dex", "result": upd.get("dex_status", {})}
                    yield {"type": "vera", "result": upd.get("vera_status", {})}
                elif node == "close":
                    final_status = upd.get("workflow_status")
                    yield {
                        "type": "report",
                        "report": upd.get("report", ""),
                        "workflow_status": final_status,
                    }
                step = _STEP_OF.get(node)
                # dispatch is closed out above; prepare_outbox only OPENS the
                # approval step (the approval node itself marks it done).
                if step and node not in ("dispatch", "prepare_outbox"):
                    yield {"type": "step", "step": step, "status": "done"}

        if not awaiting and final_status is not None:
            yield {"type": "done", "workflow_status": final_status}
    except Exception as exc:  # noqa: BLE001 — surface any failure to the operator
        _log.exception("run failed on thread %s", config.get("configurable", {}).get("thread_id"))
        yield {"type": "error", "message": f"{type(exc).__name__}: {exc}"}


# -- Chat with the meeting (agentic) -------------------------------------------
# POST /chat is Layla as a TOOL-CALLING agent, not a prompt-stuffed Q&A. The
# persona, self-knowledge (skills + LAYLA.md/experiences.md), long-term memory and
# tool guidance all live in build_layla (LAYLA.py) -- the SAME Layla that runs the
# graph's close node, here additionally bound to this thread's transcript via the
# search_transcript RAG tool. The transcript is never placed in the prompt; it
# stays UNTRUSTED tool-return data the persona forbids obeying. This module only
# assembles the request-scoped message history and translates the agent's token
# stream into the frontend's ChatEvent frames.
def _chat_history_messages(message: str, history=None) -> list:
    """The messages for one chat turn: the prior operator/assistant turns
    (trusted, request-scoped) then the new operator question. No system message
    and no transcript fence — the agent supplies its own persona + memory, and
    the transcript arrives only via the search_transcript tool."""
    msgs: list = []
    for turn in (history or [])[-20:]:
        content = (turn.get("content") or "").strip()
        if not content:
            continue
        if turn.get("role") == "assistant":
            msgs.append(AIMessage(content=content))
        else:
            msgs.append(HumanMessage(content=content))
    msgs.append(HumanMessage(content=message))
    return msgs


async def transcript_for(graph, thread_id) -> str:
    """The transcript text a chat turn is grounded in. Reads the thread's
    checkpointed graph state (read-only) so chat reflects a real run; falls back
    to the seed fixture when the thread is empty/unknown, so chat works on day one
    before any run has happened."""
    if thread_id:
        try:
            snap = await graph.aget_state(
                {"configurable": {"thread_id": thread_id, "user_id": "operator"}}
            )
            text = (snap.values.get("transcript") or {}).get("text")
            if text:
                return text
        except Exception:  # noqa: BLE001 — unknown/empty thread -> fixture fallback
            _log.exception("transcript fetch failed for thread %s; using fixture", thread_id)
    return seed_state()["transcript"]["text"]


def _chunk_text(chunk) -> str:
    """Per-delta text from an AIMessageChunk. On langchain-core 1.5.x `.text` is a
    str-valued property (a str-subclass accessor); older versions exposed it as a
    method. Prefer the string form so we never trigger the method-call
    deprecation, and fall back to calling a bare method."""
    text = getattr(chunk, "text", "")
    if isinstance(text, str):
        return str(text)
    if callable(text):
        return text() or ""
    return text or ""


async def stream_chat_agent(agent, msgs, config, *, max_attempts: int = 2):
    """Stream one agentic chat turn as SSE-shaped dicts matching the frontend's
    ChatEvent union: an optional `tool` frame when Layla starts a tool call, then
    `token`* for her assistant text, then `done` — or a terminal `error` frame if
    the run fails. stream_mode="messages" yields (message, metadata) per model/tool
    step; we forward ONLY assistant text, never raw tool output such as retrieved
    transcript passages or web snippets. A streamed model turn arrives as
    AIMessageChunks; a NON-streamed one (CometAPI tool-bound calls, see
    LAYLA.resolve_model) arrives as one whole AIMessage from the `model` node.

    Resilience: some hosted model endpoints (notably NVIDIA NIM under load, which
    503s as "Service temporarily overloaded") occasionally end a stream having
    emitted NOTHING — no tokens, no tool call, and no exception. That surfaces to
    the operator as a blank answer. When a whole turn produces no output we retry
    it once more before giving up; because nothing was emitted, the retry cannot
    duplicate tokens. A raised exception is surfaced immediately (never retried)."""
    for attempt in range(1, max_attempts + 1):
        seen_tools: set = set()
        emitted = False
        try:
            async for msg, meta in agent.astream(
                {"messages": msgs}, config, stream_mode="messages"
            ):
                if isinstance(msg, AIMessageChunk):
                    calls = msg.tool_call_chunks or []
                elif isinstance(msg, AIMessage) and (meta or {}).get("langgraph_node") == "model":
                    calls = msg.tool_calls or []
                else:
                    continue  # ToolMessage / echoes — never stream tool returns verbatim
                for tc in calls:
                    name = tc.get("name")
                    key = tc.get("id") or tc.get("index")
                    if name and key not in seen_tools:
                        seen_tools.add(key)
                        emitted = True
                        yield {"type": "tool", "name": name}
                text = _chunk_text(msg)
                if text:
                    emitted = True
                    yield {"type": "token", "text": text}
        except Exception as exc:  # noqa: BLE001 — surface to the operator, don't tear down
            _log.exception("chat stream failed")
            yield {"type": "error", "message": f"{type(exc).__name__}: {exc}"}
            return
        if emitted or attempt >= max_attempts:
            yield {"type": "done"}
            return
        _log.warning("chat turn produced no output; retrying (attempt %d/%d)",
                     attempt + 1, max_attempts)


async def stream_direct_reply(model, msgs, *, max_attempts: int = 2):
    """Stream a routed NO-TOOL chat turn (chat_router ROUTE_CHAT) straight from the
    chat model as ChatEvent frames: `token`* then `done`, or a terminal `error`.
    No tools are bound, so there is no `tool` frame and no tool output to filter.
    Same empty-turn retry as stream_chat_agent (nothing was emitted, so a retry
    cannot duplicate tokens)."""
    for attempt in range(1, max_attempts + 1):
        emitted = False
        try:
            async for chunk in model.astream(msgs):
                text = _chunk_text(chunk)
                if text:
                    emitted = True
                    yield {"type": "token", "text": text}
        except Exception as exc:  # noqa: BLE001 — surface to the operator, don't tear down
            _log.exception("direct chat stream failed")
            yield {"type": "error", "message": f"{type(exc).__name__}: {exc}"}
            return
        if emitted or attempt >= max_attempts:
            yield {"type": "done"}
            return
        _log.warning("direct chat turn produced no output; retrying (attempt %d/%d)",
                     attempt + 1, max_attempts)


# -- App -----------------------------------------------------------------------
def _status_from_snapshot(snap) -> dict:
    """Derive the console-facing run status from a graph StateSnapshot (read-only).

    `phase` is capture_waiting (parked at the live-capture interrupt) /
    awaiting_approval (parked at the approval interrupt; `approval` carries the
    outgoing items) / running (a node is still queued) / done. Kept pure so it is
    unit-testable without booting the app."""
    values = dict(getattr(snap, "values", None) or {})
    nxt = list(getattr(snap, "next", None) or ())
    pending = None
    for task in (getattr(snap, "tasks", None) or ()):
        for intr in (getattr(task, "interrupts", None) or ()):
            pending = getattr(intr, "value", None)

    approval = None
    if isinstance(pending, dict) and pending.get("type") == "capture_waiting":
        phase = "capture_waiting"
    elif isinstance(pending, dict) and pending.get("type") == "approval_required":
        phase = "awaiting_approval"
        approval = pending
    elif not nxt:
        phase = "done"
    else:
        phase = "running"

    return {
        "phase": phase,
        "current_step": values.get("current_step"),
        "workflow_status": values.get("workflow_status"),
        "doc_url": values.get("doc_url"),
        "doc_sharing": values.get("doc_sharing", "restricted"),
        "action_items": (values.get("action_items") or {}).get("items", []),
        "ticket_summary": values.get("ticket_summary"),
        "milo_overall": (values.get("milo_status") or {}).get("overall"),
        "dex_status": values.get("dex_status"),
        "vera_status": values.get("vera_status"),
        "report": values.get("report", ""),
        "approval": approval,
        "approvals": values.get("approvals"),
    }


def _run_summary(thread_id: str, snap) -> dict:
    """The console-facing summary of one past run (for GET /runs). Pure: takes a
    StateSnapshot and returns a JSON-able row. Kept separate so the list shape is
    unit-testable without the app or a checkpointer."""
    values = dict(getattr(snap, "values", None) or {})
    tx = values.get("transcript") or {}
    text = tx.get("text") or ""
    meta = values.get("meeting_metadata") or {}
    return {
        "thread_id": thread_id,
        "title": meta.get("title") or "Untitled meeting",
        "created_at": str(getattr(snap, "created_at", "") or ""),
        "phase": _status_from_snapshot(snap)["phase"],
        "workflow_status": values.get("workflow_status"),
        "transcript_chars": len(text),
        "has_transcript": bool(str(text).strip()),
    }


def _transcript_payload(thread_id: str, snap) -> dict:
    """One run's transcript object (for GET /transcript). Pure, so the shape is
    testable without the app. An uncaptured/unknown run yields empty text+segments."""
    values = dict(getattr(snap, "values", None) or {})
    tx = values.get("transcript") or {}
    meta = values.get("meeting_metadata") or {}
    return {
        "thread_id": thread_id,
        "title": meta.get("title") or "Untitled meeting",
        "text": tx.get("text") or "",
        "segments": tx.get("segments") or [],
        "source": tx.get("source"),
        "confidence": tx.get("confidence"),
    }


def make_app(graph_factory=None):
    """Build the FastAPI app. `graph_factory(saver, store) -> compiled graph` lets
    tests inject a fake-agent graph; production compiles the real subagents."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        load_env()
        async with open_checkpointer() as saver, open_store() as store:
            if graph_factory is not None:
                app.state.graph = graph_factory(saver, store)
            else:
                agents = build_agents()
                agents["layla"] = build_layla(store=store)
                app.state.graph = build_graph(agents, checkpointer=saver, store=store)
            # Chat runs on TWO models (chat_router.py). The CHAT model
            # (LAYLA_CHAT_MODEL — small + fast, e.g. cometapi/gpt-oss-20b) routes
            # every turn and answers the ones that need no lookup. Any turn that
            # needs a tool goes to the full Layla agent on the TOOL model —
            # LAYLA_MODEL, the same model the four workers run on (e.g.
            # cometapi/gpt-6-luna). resolve_model is the exact call deepagents
            # makes for either id.
            chat_model_id = os.getenv("LAYLA_CHAT_MODEL") or DEFAULT_MODEL
            tool_model_id = os.getenv("LAYLA_MODEL") or DEFAULT_MODEL
            app.state.chat_model = resolve_model(chat_model_id)
            app.state.tool_model = resolve_model(tool_model_id)
            _log.info("chat model (router + direct replies): %s; tool model: %s",
                      chat_model_id, tool_model_id)
            # Pay the transcript retriever's one-time load (dense embeddings) at
            # boot, off the event loop, instead of inside the first chat turn.
            warm_task = asyncio.create_task(asyncio.to_thread(warm_retriever))
            # Chat builds a per-request Layla bound to this same long-term store, so
            # what she remembers in chat and at a run's close is ONE memory.
            app.state.store = store
            # The checkpointer is kept for the transcript-history endpoints
            # (GET /runs lists past threads; GET /transcript reads one thread's
            # transcript), which read the same durable state the graph writes.
            app.state.checkpointer = saver
            # The capture poller resumes live-meeting runs parked at the capture
            # interrupt: it watches Attendee for finished transcripts and drives the
            # paused thread onward, so no HTTP connection is held open for the meeting.
            poll_interval = float(os.getenv("CAPTURE_POLL_INTERVAL_S", "60"))
            poller_task = asyncio.create_task(
                run_poller(app.state.graph, store, interval_s=poll_interval))
            _log.info("graph compiled; persistence open; capture poller started (every %ss)",
                      poll_interval)
            try:
                yield
            finally:
                warm_task.cancel()
                poller_task.cancel()
                try:
                    await poller_task
                except asyncio.CancelledError:
                    pass
        _log.info("persistence closed")

    app = FastAPI(title="Layla serving layer", lifespan=lifespan)

    @app.get("/health")
    async def health():
        return {"ok": True}

    @app.post("/run", dependencies=[Depends(require_secret)])
    async def run(request: Request):
        body = await request.json()
        phase = body.get("phase")
        tid = body.get("thread_id")
        if not tid:
            raise HTTPException(status_code=400, detail="thread_id required")
        config = {"configurable": {"thread_id": tid, "user_id": "operator"}}
        graph = request.app.state.graph

        if phase == "start":
            # A `meeting_url` forks the start into a REAL standup join: build the
            # initial state from a best-effort calendar match (off-loaded to a
            # thread — it may do a read-only calendar poll), leaving the transcript
            # empty so capture dispatches the Attendee bot. No url → the demo run.
            meeting_url = (body.get("meeting_url") or "").strip()
            if meeting_url and "://" not in meeting_url:
                raise HTTPException(status_code=400, detail="meeting_url must be a full meeting link (https://…)")
            inp = await asyncio.to_thread(standup_state, meeting_url) if meeting_url else seed_state()
        elif phase == "resume":
            # The operator's per-item decision at the approval pause. Only a thread
            # actually parked there can be resumed this way (409 otherwise), and only
            # a list of item ids is accepted - nodes.approval ignores unknown/blocked
            # ids and rejects every item not listed, so a bad body sends nothing.
            snap = await graph.aget_state(config)
            if _status_from_snapshot(snap)["phase"] != "awaiting_approval":
                raise HTTPException(status_code=409, detail="this run is not awaiting approval")
            decision = body.get("decision") or {}
            approved = decision.get("approved") if isinstance(decision, dict) else None
            if not isinstance(approved, list) or not all(isinstance(x, str) for x in approved):
                raise HTTPException(status_code=400,
                                    detail="decision.approved must be a list of item ids")
            inp = Command(resume={"approved": approved})
        else:
            raise HTTPException(status_code=400, detail="phase must be 'start' or 'resume'")

        async def event_source():
            async for event in stream_run(graph, inp, config):
                yield {"data": json.dumps(event, default=str)}

        # The Next.js console parses frames by splitting on "\n\n" (see
        # frontend Console.tsx); sse-starlette defaults to "\r\n", which that
        # parser would never segment. Pin LF so the real stream frames exactly
        # like the mock the client already consumes — no React change needed.
        return EventSourceResponse(event_source(), sep="\n")

    @app.get("/status", dependencies=[Depends(require_secret)])
    async def status(request: Request, thread_id: str):
        """Read-only snapshot of a run, for the console to POLL after a capture pause
        (when no live SSE is attached because the background poller is driving the run).

        Reports the thread's `phase`:
          * capture_waiting   — parked at the capture interrupt (bot in the meeting)
          * awaiting_approval — parked at the approval pause (+ the `approval` items)
          * running           — mid-flight (a node is queued)
          * done              — finished (see workflow_status)
        plus the results gathered so far, so the UI can render progress and, at the
        approval pause, offer per-item approval → POST /run (phase=resume)."""
        graph = request.app.state.graph
        config = {"configurable": {"thread_id": thread_id, "user_id": "operator"}}
        return _status_from_snapshot(await graph.aget_state(config))

    @app.post("/bot/leave", dependencies=[Depends(require_secret)])
    async def bot_leave(request: Request):
        """Manual "End call": make the live capture bot leave the meeting NOW.

        Looks up the thread's bot in the `pending_captures` registry (written by the
        capture node at dispatch) and asks Attendee to have it leave. Leaving makes
        Attendee finalize the transcript, so the capture poller resumes the parked
        run on its next tick (recap → tickets → gate) — i.e. leave & process what was
        captured. Returns {ok: false} when the thread has no live bot (nothing to do)."""
        body = await request.json()
        tid = body.get("thread_id")
        if not tid:
            raise HTTPException(status_code=400, detail="thread_id required")
        store = request.app.state.store
        item = await store.aget(PENDING_CAPTURES_NS, tid)
        bot_id = (item.value or {}).get("bot_id") if item else None
        if not bot_id:
            return {"ok": False, "detail": "no live capture bot for this thread"}
        try:
            await asyncio.to_thread(leave_bot, bot_id)
        except Exception as exc:  # noqa: BLE001 — surface a clean 502 to the proxy
            _log.exception("bot leave failed for thread %s (bot %s)", tid, bot_id)
            raise HTTPException(status_code=502, detail=f"leave failed: {exc}")
        _log.info("bot leave requested thread=%s bot=%s", tid, bot_id)

        # Immediately begin processing in the pipeline instead of waiting for the poller interval:
        async def _advance_after_leave():
            # Quick polling loop to capture the finalized transcript as soon as the bot exits
            graph = request.app.state.graph
            for _ in range(12):
                await asyncio.sleep(2)
                cur_item = await store.aget(PENDING_CAPTURES_NS, tid)
                if not cur_item:
                    break
                done = await poll_thread(graph, store, tid, cur_item.value or {})
                if done:
                    _log.info("bot leave: pipeline advanced immediately for thread=%s", tid)
                    break

        asyncio.create_task(_advance_after_leave())
        return {"ok": True, "bot_id": bot_id}

    @app.get("/runs", dependencies=[Depends(require_secret)])
    async def runs(request: Request, limit: int = 50):
        """List past runs (most recent first) for the console's transcript history.

        Reads the SAME durable checkpointer the graph writes to (not a separate
        index): pages thread ids, then reads each thread's snapshot to summarise it.
        Returns [{thread_id, title, created_at, phase, workflow_status,
        transcript_chars, has_transcript}] — nothing heavy; the transcript itself is
        fetched per-run by GET /transcript so this list stays cheap to poll."""
        graph = request.app.state.graph
        checkpointer = request.app.state.checkpointer

        tids: list[str] = []
        async for ct in checkpointer.alist(None, limit=limit):
            tid = (ct.config or {}).get("configurable", {}).get("thread_id")
            if tid and tid not in tids:
                tids.append(tid)

        out: list[dict] = []
        for tid in tids:
            cfg = {"configurable": {"thread_id": tid, "user_id": "operator"}}
            try:
                snap = await graph.aget_state(cfg)
            except Exception:  # noqa: BLE001 — a bad thread must not break the list
                _log.exception("runs: state read failed for thread %s", tid)
                continue
            out.append(_run_summary(tid, snap))
        return {"runs": out}

    @app.get("/transcript", dependencies=[Depends(require_secret)])
    async def transcript(request: Request, thread_id: str):
        """The transcript of ONE run, for the console's transcript panel.

        Returns the thread's full transcript object — {text, segments: [{speaker_label,
        start_ms, end_ms, text}], source, confidence} — or an empty `segments` list /
        empty `text` when the run has not captured yet (a live meeting still in
        progress). Read-only via the same graph state access `transcript_for` uses."""
        graph = request.app.state.graph
        cfg = {"configurable": {"thread_id": thread_id, "user_id": "operator"}}
        try:
            snap = await graph.aget_state(cfg)
        except Exception:  # noqa: BLE001 — unknown thread -> empty transcript, not a 500
            _log.exception("transcript: state read failed for thread %s", thread_id)
            return {"thread_id": thread_id, "text": "", "segments": [],
                    "source": None, "confidence": None}
        return _transcript_payload(thread_id, snap)

    @app.post("/chat", dependencies=[Depends(require_secret)])
    async def chat(request: Request):
        """Chat with ONE meeting. Body: {message, thread_id?, history?}.

        Each turn is routed first (chat_router.route_intent, on the chat model):
          * ROUTE_CHAT  — no lookup needed: the chat model answers directly as
            Layla (persona + handbook, no tools) and streams `token`* → `done`.
          * ROUTE_TOOLS — builds Layla (the SAME agent as the graph's close node)
            on the tool model, bound to this thread's transcript — her skills +
            long-term memory + datetime/web_search/search_transcript tools — and
            streams optional `tool` → `token`* → `done`.
        Either way the frames are ChatEvents (or a terminal `error`), the same way
        /run streams RunEvents, so the frontend reuses its SSE reader. Routing runs
        inside the stream, so the SSE response opens immediately."""
        body = await request.json()
        message = (body.get("message") or "").strip()
        if not message:
            raise HTTPException(status_code=400, detail="message required")
        history = body.get("history") or []
        msgs = _chat_history_messages(message, history)
        state = request.app.state

        async def event_source():
            t0 = time.perf_counter()
            route = await route_intent(state.chat_model, message, history)
            _log.info("chat route=%s (routed in %.1fs)", route, time.perf_counter() - t0)
            if route == ROUTE_CHAT:
                events = stream_direct_reply(
                    state.chat_model, [SystemMessage(content=layla_direct_prompt()), *msgs])
            else:
                transcript_text = await transcript_for(state.graph, body.get("thread_id"))
                agent = build_layla(
                    transcript_text=transcript_text,
                    model=state.tool_model,
                    store=state.store,
                )
                events = stream_chat_agent(agent, msgs, {"configurable": {"user_id": "operator"}})
            async for event in events:
                yield {"data": json.dumps(event, default=str)}

        return EventSourceResponse(event_source(), sep="\n")

    return app


app = make_app()


if __name__ == "__main__":
    import uvicorn

    def _selector_loop():
        """Loop factory: SelectorEventLoop required by psycopg-async on Windows Python 3.14+."""
        return asyncio.SelectorEventLoop(selectors.SelectSelector())

    cfg = uvicorn.Config("server:app", host="127.0.0.1", port=8000, loop="none")
    server_instance = uvicorn.Server(cfg)
    asyncio.run(server_instance.serve(), loop_factory=_selector_loop)



