"""Capture-pause + background-poller tests.

The `capture` node now dispatches a live meeting bot and `interrupt()`s instead of
blocking; the poller (orchestration/capture_poller) resumes the parked thread when the
transcript is ready. These prove: capture pauses with a `capture_waiting` payload and
resumes to run the pipeline; dispatch is idempotent across the resume re-run; and the
poller resumes/leaves/clears on completion, drops stale records, and fails on timeout.

Attendee is faked by monkeypatching the module-level functions on the `capture` package
(the node/poller import them at call time) — the house pattern; no network is touched.
No pytest-asyncio: async scenarios run via asyncio.run, as elsewhere in the suite.
"""

import asyncio
import time

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

import capture as capture_pkg
from orchestration import capture_poller
from orchestration.graph import build_graph
from orchestration.nodes import PENDING_CAPTURES_NS


class FakeAgent:
    def __init__(self, structured):
        self._structured = structured
        self.seen = None

    async def ainvoke(self, inp, config=None):
        self.seen = inp
        return {"structured_response": self._structured, "messages": []}


def _agents(milo_overall="COMPLETE"):
    return {
        "ivy": FakeAgent({"doc_url": "https://doc", "doc_sharing": "restricted",
            "action_items": [{"item_id": "i1", "task": "Audit", "owner_claim": "Sarah",
                              "source_segment_ids": ["s0"]}]}),
        "milo": FakeAgent({"ticket_summary": {"project_key": "P", "board_url": "u",
            "tickets": [{"key": "P-1", "url": "https://j/P-1"}], "unassigned_count": 0,
            "status": milo_overall}, "milo_overall": milo_overall, "created": ["P-1"]}),
        "dex": FakeAgent({"overall": "DRAFT",
            "drafts": [{"draft_id": "d1", "to": "sarah@acme.com", "subject": "Recap"}]}),
        "vera": FakeAgent({"overall": "READY",
            "messages": [{"target": "#eng", "kind": "channel", "text": "Standup recap"}]}),
    }


class FakeTransport:
    """No network: Dex's draft reads back as addressed to the confirmed recipient."""

    def __init__(self):
        self.sent, self.posted = [], []

    def read_email(self, draft_id):
        return {"to": ["sarah@acme.com"], "cc": [], "bcc": [], "subject": "Recap", "body": "b"}

    def send_email(self, draft_id):
        self.sent.append(draft_id)
        return "m1"

    def post_slack(self, item):
        self.posted.append(item["target"])
        return "t1"


def _live_initial():
    """A standup join: NO transcript (so capture dispatches a bot) + a conference_uri;
    internal recipients + a channel + COMPLETE milo so the gate passes after capture."""
    return {
        "meeting_metadata": {"title": "Standup", "organiser_email": "lead@acme.com",
            "conference_uri": "https://meet.google.com/abc-defg-hij",
            "attendees": [{"display_name": "Sarah Chen", "email": "sarah@acme.com", "present": True}]},
        "roster": {"source": "calendar_invite", "entries": [
            {"display_name": "Sarah Chen", "email": "sarah@acme.com", "aliases": ["Sarah"]}]},
        "recipients": {"to": ["sarah@acme.com"], "bcc": []},
        "channels": [{"target": "#eng", "kind": "channel"}],
        "operator_profile": {},
    }


async def _drain(graph, inp, config):
    chunks = []
    async for mode, data in graph.astream(inp, config, stream_mode=["updates", "tasks"]):
        chunks.append((mode, data))
    return chunks


def _interrupt_values(chunks):
    values = []
    for mode, data in chunks:
        if mode == "updates" and isinstance(data, dict) and "__interrupt__" in data:
            values.extend(i.value for i in data["__interrupt__"])
    return values


def test_capture_interrupts_then_resume_runs_pipeline(monkeypatch):
    """Live run: capture dispatches the bot and pauses with a capture_waiting payload
    (Ivy hasn't run); resuming with a transcript continues the whole pipeline."""
    calls = {"dispatch": 0}

    def fake_dispatch(uri, bot_name=None):
        calls["dispatch"] += 1
        return "bot-1"

    monkeypatch.setattr(capture_pkg, "dispatch_bot", fake_dispatch)
    agents = _agents()
    graph = build_graph(agents, checkpointer=InMemorySaver(), store=InMemoryStore(),
                        transport=FakeTransport())
    config = {"configurable": {"thread_id": "cap1", "user_id": "operator"}}
    transcript = {"text": "Sarah will audit API limits", "source": "deepgram",
                  "segments": [{"segment_id": "s0", "text": "audit"}]}

    async def scenario():
        first = await _drain(graph, _live_initial(), config)
        vals = _interrupt_values(first)
        assert vals and vals[0]["type"] == "capture_waiting"
        assert vals[0]["bot_id"] == "bot-1"
        assert agents["ivy"].seen is None  # paused before Ivy
        second = await _drain(graph, Command(resume=transcript), config)
        vals = _interrupt_values(second)
        assert vals and vals[0]["type"] == "approval_required"  # pipeline ran to the pause
        await _drain(graph, Command(resume={"approved": ["email:d1", "slack:0"]}), config)
        return (await graph.aget_state(config)).values

    final = asyncio.run(scenario())
    assert calls["dispatch"] == 1  # idempotent: not re-dispatched on the resume re-run
    assert final["transcript"]["text"] == "Sarah will audit API limits"
    assert agents["ivy"].seen is not None
    assert final["workflow_status"] == "COMPLETE"


def test_poller_resumes_completed_bot_and_leaves(monkeypatch):
    """A pending capture whose bot has finished: the poller fetches the transcript,
    resumes the thread up to the operator-approval pause (nothing sent), tells the
    bot to leave, and clears the record."""
    monkeypatch.setattr(capture_pkg, "dispatch_bot", lambda uri, bot_name=None: "bot-7")
    monkeypatch.setattr(capture_pkg, "get_bot",
                        lambda bid: {"state": "ended", "transcription_state": "complete"})
    monkeypatch.setattr(capture_pkg, "fetch_transcript",
                        lambda bid: {"text": "done", "source": "deepgram", "segments": []})
    left = []
    monkeypatch.setattr(capture_pkg, "leave_bot", lambda bid: left.append(bid))

    agents = _agents()
    store = InMemoryStore()
    transport = FakeTransport()
    graph = build_graph(agents, checkpointer=InMemorySaver(), store=store, transport=transport)
    config = {"configurable": {"thread_id": "cap2", "user_id": "operator"}}

    async def scenario():
        await _drain(graph, _live_initial(), config)  # parks at capture, writes the record
        rec = await store.aget(PENDING_CAPTURES_NS, "cap2")
        assert rec is not None and rec.value["bot_id"] == "bot-7"
        await capture_poller.poll_once(graph, store)
        snap = await graph.aget_state(config)
        gone = await store.aget(PENDING_CAPTURES_NS, "cap2")
        return snap, gone

    snap, gone = asyncio.run(scenario())
    assert left == ["bot-7"]
    assert gone is None
    assert snap.values["transcript"]["text"] == "done"
    assert snap.next == ("approval",)          # headless run waits for the operator
    assert transport.sent == [] and transport.posted == []


def test_poller_drops_stale_record_without_polling(monkeypatch):
    """A record whose thread is NOT parked at capture (unknown/finished) is dropped
    without ever contacting Attendee — guards against a double-resume after a restart."""
    polled = []
    monkeypatch.setattr(capture_pkg, "get_bot",
                        lambda bid: polled.append(bid) or {"transcription_state": "complete"})
    monkeypatch.setattr(capture_pkg, "leave_bot", lambda bid: None)
    store = InMemoryStore()
    graph = build_graph(_agents(), checkpointer=InMemorySaver(), store=store,
                        transport=FakeTransport())

    async def scenario():
        await store.aput(PENDING_CAPTURES_NS, "ghost",
                         {"bot_id": "b", "deadline": time.time() + 9999}, index=False)
        await capture_poller.poll_once(graph, store)
        return await store.aget(PENDING_CAPTURES_NS, "ghost")

    gone = asyncio.run(scenario())
    assert gone is None
    assert polled == []  # never polled Attendee for an unparked thread


def test_poller_times_out_and_fails(monkeypatch):
    """Past the deadline with no transcript: the poller ejects the bot and ends the run
    FAILED (Ivy never runs)."""
    monkeypatch.setattr(capture_pkg, "dispatch_bot", lambda uri, bot_name=None: "bot-9")
    monkeypatch.setattr(capture_pkg, "get_bot",
                        lambda bid: {"state": "joined", "transcription_state": "in_progress"})
    left = []
    monkeypatch.setattr(capture_pkg, "leave_bot", lambda bid: left.append(bid))

    agents = _agents()
    store = InMemoryStore()
    graph = build_graph(agents, checkpointer=InMemorySaver(), store=store,
                        transport=FakeTransport())
    config = {"configurable": {"thread_id": "cap4", "user_id": "operator"}}

    async def scenario():
        await _drain(graph, _live_initial(), config)
        rec = await store.aget(PENDING_CAPTURES_NS, "cap4")  # push the deadline into the past
        value = dict(rec.value)
        value["deadline"] = time.time() - 1
        await store.aput(PENDING_CAPTURES_NS, "cap4", value, index=False)
        await capture_poller.poll_once(graph, store)
        final = (await graph.aget_state(config)).values
        gone = await store.aget(PENDING_CAPTURES_NS, "cap4")
        return final, gone

    final, gone = asyncio.run(scenario())
    assert left == ["bot-9"]
    assert gone is None
    assert final["workflow_status"] == "FAILED"
    assert agents["ivy"].seen is None
