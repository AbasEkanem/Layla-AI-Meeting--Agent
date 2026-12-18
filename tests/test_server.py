"""Unit tests for the FastAPI serving layer (server.py) — no network, no real
subagents, no Postgres. They drive `stream_run` against a fake-agent graph with
an InMemorySaver (never the lifespan's real persistence) and check the seed
fixture and the internal-secret guard."""

import asyncio
import os

import pytest
from fastapi import HTTPException
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

import server
from orchestration.graph import build_graph
from orchestration.payloads import build_ivy_payload
from orchestration.routing import required_doc_sharing


class FakeAgent:
    def __init__(self, structured):
        self._structured = structured

    async def ainvoke(self, inp, config=None):
        return {"structured_response": self._structured, "messages": []}


def _fake_agents(milo_overall="COMPLETE"):
    return {
        "ivy": FakeAgent({"doc_url": "https://doc", "doc_sharing": "restricted",
            "action_items": [{"item_id": "i1", "task": "Ship the fix",
                              "owner_claim": "Sam", "source_segment_ids": ["s0"]}]}),
        "milo": FakeAgent({"ticket_summary": {"project_key": "NW", "board_url": "u",
            "tickets": [{"key": "NW-1", "url": "https://j/NW-1"}],
            "unassigned_count": 0, "status": milo_overall},
            "milo_overall": milo_overall, "created": ["NW-1"]}),
        "dex": FakeAgent({"overall": "DRAFT",
            "drafts": [{"draft_id": "d1", "to": "liaison@acme.co", "subject": "Recap"}]}),
        "vera": FakeAgent({"overall": "READY",
            "messages": [{"target": "#nw", "kind": "channel", "text": "Kickoff recap"}]}),
    }


class FakeTransport:
    def __init__(self):
        self.sent, self.posted = [], []

    def read_email(self, draft_id):
        return {"to": ["liaison@acme.co"], "cc": [], "bcc": [], "subject": "Recap",
                "body": "Hello"}

    def send_email(self, draft_id):
        self.sent.append(draft_id)
        return "m1"

    def post_slack(self, item):
        self.posted.append(item["target"])
        return "t1"


def _graph(transport=None):
    return build_graph(_fake_agents(), checkpointer=InMemorySaver(),
                       transport=transport or FakeTransport())


def _external_state():
    """Like the seed fixture: one external recipient, which the approval pause
    flags as external (the operator decides per item)."""
    return {
        "transcript": {"text": "Sam will ship the fix", "source": "deepgram"},
        "meeting_metadata": {"title": "Kickoff", "organiser_email": "priya@northwind.io",
                             "attendees": [{"display_name": "Sam Rivera", "email": "sam@northwind.io"}]},
        "roster": {"source": "calendar_invite", "entries": [
            {"display_name": "Sam Rivera", "email": "sam@northwind.io", "aliases": ["Sam"]}]},
        "recipients": {"to": ["sam@northwind.io", "liaison@acme.co"], "bcc": []},
        "channels": [{"target": "#nw", "kind": "channel"}],
        "operator_profile": {},
    }


async def _events(graph, inp, config):
    return [e async for e in server.stream_run(graph, inp, config)]


def _types(events):
    return [e["type"] for e in events]


# -- Seed fixture --------------------------------------------------------------
def test_seed_state_satisfies_ivy_contract_and_holds_external():
    state = server.seed_state()
    # payload builder must not raise (transcript.text + attendees present)
    build_ivy_payload(state)
    sharing = required_doc_sharing(
        state["recipients"], state["channels"],
        state["meeting_metadata"]["organiser_email"])
    assert sharing["external_approval_required"] is True
    assert sharing["level"] == "anyone_with_link"


# -- stream_run translation ----------------------------------------------------
def test_start_streams_to_approval_and_sends_nothing():
    """A start stream runs ivy → milo → dispatch → dex ∥ vera (compose) and STOPS
    at the approval pause: an `approval_required` event lists every outgoing item,
    nothing is sent, and no `report`/`done` arrives on this pass."""
    transport = FakeTransport()
    graph = _graph(transport)
    config = {"configurable": {"thread_id": "srv-start"}}
    events = asyncio.run(_events(graph, _external_state(), config))
    kinds = _types(events)
    for expected in ("ivy", "milo", "dex", "vera", "approval_required"):
        assert expected in kinds, f"{expected} missing from start stream"
    assert "done" not in kinds and "report" not in kinds
    assert {"type": "step", "step": "dispatch", "status": "done"} in events
    assert {"type": "step", "step": "approval", "status": "waiting"} in events
    appr = next(e for e in events if e["type"] == "approval_required")
    email = next(i for i in appr["items"] if i["kind"] == "email")
    assert email["external"] is True and email["body"] == "Hello"
    assert transport.sent == [] and transport.posted == []


def test_resume_with_decision_delivers_only_approved_then_done():
    transport = FakeTransport()
    graph = _graph(transport)
    config = {"configurable": {"thread_id": "srv-resume"}}
    asyncio.run(_events(graph, _external_state(), config))
    events = asyncio.run(_events(graph, Command(resume={"approved": ["slack:0"]}), config))
    kinds = _types(events)
    assert "approval_decided" in kinds and "report" in kinds and kinds[-1] == "done"
    assert transport.sent == [] and transport.posted == ["#nw"]
    decided = next(e for e in events if e["type"] == "approval_decided")
    assert decided["approved"] == ["slack:0"] and decided["rejected"] == ["email:d1"]
    assert events[-1]["workflow_status"] == "COMPLETE"


def test_step_ids_are_console_ids():
    """Every step frame the stream emits must use a StepId the console knows."""
    graph = _graph()
    config = {"configurable": {"thread_id": "srv-steps"}}
    events = asyncio.run(_events(graph, _external_state(), config))
    events += asyncio.run(_events(graph, Command(resume={"approved": ["email:d1"]}), config))
    steps = {e["step"] for e in events if e["type"] == "step"}
    assert steps <= {"capture", "ivy", "resolve", "milo", "dispatch", "fanout",
                     "approval", "deliver", "close"}
    assert {"approval", "deliver", "close"} <= steps


def test_error_in_stream_becomes_error_event():
    class Boom:
        async def astream(self, *a, **k):
            raise RuntimeError("kaboom")
            yield  # pragma: no cover — makes this an async generator

    events = asyncio.run(_events(Boom(), {}, {"configurable": {"thread_id": "x"}}))
    assert events[-1]["type"] == "error"
    assert "kaboom" in events[-1]["message"]


# -- Internal-secret guard -----------------------------------------------------
def test_require_secret_rejects_and_accepts(monkeypatch):
    monkeypatch.delenv("LAYLA_INTERNAL_SECRET", raising=False)
    with pytest.raises(HTTPException) as e:
        asyncio.run(server.require_secret(None))
    assert e.value.status_code == 503

    monkeypatch.setenv("LAYLA_INTERNAL_SECRET", "s3cret")
    with pytest.raises(HTTPException) as e:
        asyncio.run(server.require_secret("wrong"))
    assert e.value.status_code == 401

    # correct secret -> no raise
    asyncio.run(server.require_secret("s3cret"))


# -- Chat: request-scoped message assembly (_chat_history_messages) ------------
async def _drain(agen):
    return [e async for e in agen]


def test_chat_history_messages_orders_history_and_has_no_system():
    from langchain_core.messages import SystemMessage
    msgs = server._chat_history_messages(
        "Who owns the fix?",
        history=[
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "hello"},
            {"role": "user", "content": ""},  # blank turn is dropped
        ],
    )
    # 2 non-blank history turns + the new question; NO system message — the
    # persona + transcript now live in the chat AGENT, not the request prompt.
    assert len(msgs) == 3
    assert not any(isinstance(m, SystemMessage) for m in msgs)
    assert isinstance(msgs[0], server.HumanMessage) and msgs[0].content == "hi"
    assert isinstance(msgs[1], server.AIMessage) and msgs[1].content == "hello"
    assert isinstance(msgs[-1], server.HumanMessage)
    assert msgs[-1].content == "Who owns the fix?"


def test_chat_history_messages_no_history_is_just_the_question():
    msgs = server._chat_history_messages("hi there")
    assert len(msgs) == 1
    assert isinstance(msgs[0], server.HumanMessage) and msgs[0].content == "hi there"


# -- Chat tools: hybrid transcript RAG + guarded web_search -------------------
import chat_tools  # noqa: E402


def _st_tool(transcript):
    return {t.name: t for t in chat_tools.build_chat_tools(transcript)}["search_transcript"]


def test_web_search_guarded_without_key(monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    out = chat_tools.web_search.invoke({"query": "anything"})
    assert out.startswith("ERROR:") and "TAVILY_API_KEY" in out


def test_search_transcript_bm25_finds_relevant_chunk(monkeypatch):
    # Force BM25-only (no embeddings/network) for a deterministic lexical check.
    monkeypatch.setattr(chat_tools, "_EMBEDDINGS_TRIED", True)
    monkeypatch.setattr(chat_tools, "_EMBEDDINGS", None)
    t = ("Priya: Sam, ship the OAuth callback fix to staging by Friday. "
         "Sam: Yes, I'll take it. Jordan: I'll spike Deepgram vs Whisper latency.")
    out = _st_tool(t).invoke({"query": "who owns the OAuth fix and its deadline"})
    assert "OAuth callback fix" in out and "Friday" in out


def test_search_transcript_empty_and_blank_query():
    assert _st_tool("").invoke({"query": "anything"}) == "No transcript available yet."
    assert _st_tool("Priya: hello").invoke({"query": "   "}).startswith("ERROR:")


# -- Chat: agentic streaming (stream_chat_agent) -------------------------------
class _FakeChatAgent:
    """Stands in for the compiled chat agent: yields (chunk, metadata) tuples the
    way LangGraph's stream_mode="messages" does."""

    def __init__(self, items):
        self._items = items

    async def astream(self, inp, config=None, stream_mode=None):
        for it in self._items:
            yield it


class _FlakyChatAgent:
    """Yields nothing for the first `empty_first` astream calls (a dropped/
    overloaded turn — no tokens, no error), then the given items. Drives the
    empty-turn retry in stream_chat_agent."""

    def __init__(self, items, empty_first=1):
        self._items = items
        self._empty_first = empty_first
        self.calls = 0

    async def astream(self, inp, config=None, stream_mode=None):
        self.calls += 1
        if self.calls <= self._empty_first:
            return  # async-generator (the loop below carries a yield); empty turn
        for it in self._items:
            yield it


def test_stream_chat_agent_emits_tool_then_tokens_and_skips_tool_output():
    from langchain_core.messages import ToolMessage
    items = [
        # model turn 1: a tool call (no assistant text) -> one `tool` frame
        (server.AIMessageChunk(content="", tool_call_chunks=[
            {"name": "search_transcript", "args": "", "id": "c1", "index": 0}]), {}),
        # the tool's raw return -> must NEVER be streamed to the operator
        (ToolMessage(content="RAW TRANSCRIPT PASSAGE", tool_call_id="c1"), {}),
        # model turn 2: the assistant's grounded answer -> `token` frames
        (server.AIMessageChunk(content="Sam "), {}),
        (server.AIMessageChunk(content="owns it."), {}),
    ]
    events = asyncio.run(_drain(server.stream_chat_agent(_FakeChatAgent(items), [], {})))
    assert _types(events) == ["tool", "token", "token", "done"]
    assert events[0] == {"type": "tool", "name": "search_transcript"}
    assert "".join(e["text"] for e in events if e["type"] == "token") == "Sam owns it."
    assert all("RAW TRANSCRIPT" not in e.get("text", "") for e in events)


def test_stream_chat_agent_dedupes_repeated_tool_call_chunks():
    # streamed tool-call chunks repeat the id with name=None; emit `tool` once
    items = [
        (server.AIMessageChunk(content="", tool_call_chunks=[
            {"name": "web_search", "args": "", "id": "c9", "index": 0}]), {}),
        (server.AIMessageChunk(content="", tool_call_chunks=[
            {"name": None, "args": "{\"query\":", "id": "c9", "index": 0}]), {}),
        (server.AIMessageChunk(content="done"), {}),
    ]
    events = asyncio.run(_drain(server.stream_chat_agent(_FakeChatAgent(items), [], {})))
    assert [e for e in events if e["type"] == "tool"] == [{"type": "tool", "name": "web_search"}]


def test_stream_chat_agent_error_becomes_error_event():
    class Boom:
        async def astream(self, *a, **k):
            raise RuntimeError("model down")
            yield  # pragma: no cover — makes this an async generator

    events = asyncio.run(_drain(server.stream_chat_agent(Boom(), [], {})))
    assert events[-1]["type"] == "error"
    assert "model down" in events[-1]["message"]


def test_stream_chat_agent_retries_a_silently_empty_turn():
    # First turn yields nothing (endpoint overloaded, no error); the retry
    # produces the answer. The operator sees tokens, never a blank reply.
    items = [(server.AIMessageChunk(content="Sam "), {}),
             (server.AIMessageChunk(content="owns it."), {})]
    agent = _FlakyChatAgent(items, empty_first=1)
    events = asyncio.run(_drain(server.stream_chat_agent(agent, [], {})))
    assert _types(events) == ["token", "token", "done"]
    assert agent.calls == 2  # retried exactly once
    assert "".join(e["text"] for e in events if e["type"] == "token") == "Sam owns it."


def test_stream_chat_agent_gives_up_cleanly_after_repeated_empty_turns():
    # Always empty: it must stop after max_attempts and still close with `done`
    # (a blank answer beats a hang or a crash), not loop forever.
    agent = _FlakyChatAgent([], empty_first=9)
    events = asyncio.run(_drain(server.stream_chat_agent(agent, [], {}, max_attempts=2)))
    assert _types(events) == ["done"]
    assert agent.calls == 2


# -- Chat: transcript grounding (transcript_for) -------------------------------
class _FakeSnapshot:
    def __init__(self, values):
        self.values = values


class _FakeGraphState:
    """Stands in for the compiled graph's read-only state access."""

    def __init__(self, values=None, raises=False):
        self._values = values or {}
        self._raises = raises

    async def aget_state(self, config):
        if self._raises:
            raise RuntimeError("unknown thread")
        return _FakeSnapshot(self._values)


def test_transcript_for_uses_thread_transcript_when_present():
    g = _FakeGraphState({"transcript": {"text": "live transcript text"}})
    assert asyncio.run(server.transcript_for(g, "t-1")) == "live transcript text"


def test_transcript_for_falls_back_to_fixture():
    fixture = server.seed_state()["transcript"]["text"]
    # no thread id -> fixture (aget_state never called)
    assert asyncio.run(server.transcript_for(_FakeGraphState(), None)) == fixture
    # empty state values -> fixture
    assert asyncio.run(server.transcript_for(_FakeGraphState({}), "t-x")) == fixture
    # aget_state raises (unknown thread) -> fixture
    assert asyncio.run(server.transcript_for(_FakeGraphState(raises=True), "t-x")) == fixture


# -- Part D: live standup join (paste a Meet link) -----------------------------
import capture._calendar as _cal  # noqa: E402

_MEET = "https://meet.google.com/abc-defg-hij"


def _fake_event(uri):
    """A calendar event whose joinable video URI is `uri` — the shape
    poll_upcoming_meetings returns, used to drive pre-session enrichment."""
    return {
        "id": "evt-123",
        "summary": "Daily Standup",
        "status": "confirmed",
        "start": {"dateTime": "2026-09-28T09:00:00+00:00"},
        "organizer": {"email": "priya@northwind.io"},
        "attendees": [
            {"email": "priya@northwind.io", "displayName": "Priya Shah", "responseStatus": "accepted"},
            {"email": "sam@northwind.io", "displayName": "Sam Rivera", "responseStatus": "accepted"},
            {"email": "liaison@acme.co", "displayName": "Acme Liaison", "responseStatus": "needsAction"},
        ],
        "conferenceData": {"entryPoints": [{"entryPointType": "video", "uri": uri}]},
    }


def test_standup_channels_parse(monkeypatch):
    monkeypatch.setenv("LAYLA_STANDUP_CHANNELS", "#standup, @lead , ,#eng")
    assert server._standup_channels() == [
        {"target": "#standup", "kind": "channel"},
        {"target": "@lead", "kind": "dm"},
        {"target": "#eng", "kind": "channel"},
    ]
    monkeypatch.delenv("LAYLA_STANDUP_CHANNELS", raising=False)
    assert server._standup_channels() == []


def test_recipients_from_attendees_dedupes_and_drops_none():
    attendees = [{"email": "a@x.io"}, {"email": "a@x.io"},
                 {"email": None}, {"email": "b@y.io"}]
    assert server._recipients_from_attendees(attendees) == ["a@x.io", "b@y.io"]
    assert server._recipients_from_attendees([]) == []


def test_build_pre_session_metadata_rejects_bad_url():
    with pytest.raises(ValueError):
        _cal.build_pre_session_metadata("not-a-url")


def test_build_pre_session_metadata_link_only_when_no_calendar_match(monkeypatch):
    # No event matches (or calendar empty) -> link-only metadata, but the
    # conference_uri is STILL set so capture can dispatch the Attendee bot.
    monkeypatch.setattr(_cal, "poll_upcoming_meetings", lambda *a, **k: [])
    meta = _cal.build_pre_session_metadata(_MEET)
    assert meta["conference_uri"] == _MEET
    assert meta["attendees"] == []
    assert meta["organiser_email"] is None
    assert meta["calendar_event_id"] is None


def test_build_pre_session_metadata_enriches_from_matching_event(monkeypatch):
    # A trailing slash on the pasted link must still match the event's URI
    # (join-URL normalisation), and the event's fields flow into metadata.
    monkeypatch.setattr(_cal, "poll_upcoming_meetings",
                        lambda *a, **k: [_fake_event(_MEET)])
    meta = _cal.build_pre_session_metadata(_MEET + "/")
    assert meta["title"] == "Daily Standup"
    assert meta["organiser_email"] == "priya@northwind.io"
    assert meta["calendar_event_id"] == "evt-123"
    assert meta["conference_uri"].startswith(_MEET)
    assert [a["email"] for a in meta["attendees"]] == [
        "priya@northwind.io", "sam@northwind.io", "liaison@acme.co"]


def test_standup_state_derives_recipients_and_holds_without_channels(monkeypatch):
    # Matched event, no channels configured: recipients come from invitees
    # (incl. the external liaison, which will trip the external-approval gate),
    # channels stay empty (distribution structurally holds), and there is NO
    # transcript key -> capture will dispatch the bot rather than short-circuit.
    monkeypatch.setattr(_cal, "poll_upcoming_meetings",
                        lambda *a, **k: [_fake_event(_MEET)])
    monkeypatch.delenv("LAYLA_STANDUP_CHANNELS", raising=False)
    state = server.standup_state(_MEET)
    assert "transcript" not in state
    assert state["meeting_metadata"]["conference_uri"].startswith(_MEET)
    assert state["recipients"]["to"] == [
        "priya@northwind.io", "sam@northwind.io", "liaison@acme.co"]
    assert state["channels"] == []


def test_standup_state_link_only_has_no_recipients(monkeypatch):
    # No calendar match -> no attendees -> no recipients; channels from env.
    monkeypatch.setattr(_cal, "poll_upcoming_meetings", lambda *a, **k: [])
    monkeypatch.setenv("LAYLA_STANDUP_CHANNELS", "#standup")
    state = server.standup_state(_MEET)
    assert state["recipients"]["to"] == []
    assert state["channels"] == [{"target": "#standup", "kind": "channel"}]
    assert state["meeting_metadata"]["conference_uri"] == _MEET


# -- /status snapshot derivation (the poll the console uses after a capture pause) ----
def _snap(values=None, next_=(), pending=None, created_at=""):
    """A minimal stand-in for a LangGraph StateSnapshot: .values, .next, .tasks[].interrupts."""
    import types
    interrupts = (types.SimpleNamespace(value=pending),) if pending is not None else ()
    return types.SimpleNamespace(
        values=values or {}, next=tuple(next_), created_at=created_at,
        tasks=(types.SimpleNamespace(interrupts=interrupts),),
    )


def test_status_from_snapshot_capture_waiting():
    s = server._status_from_snapshot(
        _snap(next_=("capture",), pending={"type": "capture_waiting", "bot_id": "b1"}))
    assert s["phase"] == "capture_waiting" and s["approval"] is None


def test_status_from_snapshot_awaiting_approval_carries_items():
    pending = {"type": "approval_required", "items": [{"id": "email:d1", "kind": "email"}]}
    s = server._status_from_snapshot(_snap(next_=("approval",), pending=pending))
    assert s["phase"] == "awaiting_approval"
    assert s["approval"]["items"][0]["id"] == "email:d1"


def test_status_from_snapshot_unknown_interrupt_is_running():
    s = server._status_from_snapshot(
        _snap(next_=("dispatch",), pending={"decision": {"ready": False}}))
    assert s["phase"] == "running" and s["approval"] is None


def test_status_from_snapshot_running_and_done():
    running = server._status_from_snapshot(_snap(values={"current_step": "milo"}, next_=("milo",)))
    assert running["phase"] == "running" and running["current_step"] == "milo"
    done = server._status_from_snapshot(
        _snap(values={"workflow_status": "COMPLETE", "report": "r"}, next_=()))
    assert done["phase"] == "done" and done["workflow_status"] == "COMPLETE"


# -- Transcript history: /runs + /transcript payload builders -------------------
def test_run_summary_shape():
    snap = _snap(values={
        "transcript": {"text": "hello world", "source": "deepgram"},
        "meeting_metadata": {"title": "Daily Standup"},
        "workflow_status": "COMPLETE",
    }, next_=())
    row = server._run_summary("t-1", snap)
    assert row["thread_id"] == "t-1"
    assert row["title"] == "Daily Standup"
    assert row["phase"] == "done"
    assert row["workflow_status"] == "COMPLETE"
    assert row["transcript_chars"] == len("hello world")
    assert row["has_transcript"] is True


def test_run_summary_untitled_and_empty_transcript():
    row = server._run_summary("t-2", _snap(values={}, next_=("capture",)))
    assert row["title"] == "Untitled meeting"
    assert row["has_transcript"] is False and row["transcript_chars"] == 0
    assert row["phase"] == "running"


def test_transcript_payload_shape():
    segs = [{"segment_id": "s0", "speaker_label": "Speaker 0", "text": "hi"}]
    snap = _snap(values={
        "transcript": {"text": "hi", "segments": segs, "source": "deepgram",
                       "confidence": 0.91},
        "meeting_metadata": {"title": "Kickoff"},
    })
    p = server._transcript_payload("t-3", snap)
    assert p["thread_id"] == "t-3" and p["title"] == "Kickoff"
    assert p["text"] == "hi" and p["segments"] == segs
    assert p["source"] == "deepgram" and p["confidence"] == 0.91


def test_transcript_payload_empty_when_not_captured():
    p = server._transcript_payload("t-4", _snap(values={}, next_=("capture",)))
    assert p["text"] == "" and p["segments"] == []
    assert p["source"] is None and p["confidence"] is None
