"""End-to-end tests for the hybrid graph skeleton (orchestration/graph.py) using
FAKE subagents - proves payload projection, identity resolution, the autonomous
dispatch branch, the parallel fan-out and status mapping run with no deep-agent
and no network. There is NO approval gate: the `dispatch` router fires the fan-out
automatically when the structural invariants hold, and skips it (nothing sent)
when they do not."""

import asyncio

from langgraph.checkpoint.memory import InMemorySaver

from orchestration.graph import build_graph


class FakeAgent:
    def __init__(self, structured):
        self._structured = structured
        self.seen = None

    async def ainvoke(self, inp, config=None):
        self.seen = inp
        return {"structured_response": self._structured, "messages": []}


def _initial():
    return {
        "transcript": {"text": "Sarah will audit API limits", "source": "deepgram",
                       "segments": [{"segment_id": "s0", "text": "Sarah will audit"}]},
        "meeting_metadata": {"title": "Sync", "organiser_email": "lead@acme.com",
                             "attendees": [{"display_name": "Sarah Chen",
                                            "email": "sarah@acme.com"}]},
        "roster": {"source": "calendar_invite", "entries": [
            {"display_name": "Sarah Chen", "email": "sarah@acme.com", "aliases": ["Sarah"]}]},
        "recipients": {"to": ["sarah@acme.com"], "bcc": []},
        "channels": [{"target": "#eng", "kind": "channel"}],
        "operator_profile": {},
    }


def _agents(milo_overall="COMPLETE"):
    return {
        "ivy": FakeAgent({"doc_url": "https://doc", "doc_sharing": "restricted",
            "action_items": [{"item_id": "i1", "task": "Audit API limits",
                              "owner_claim": "Sarah", "priority_signal": "blocker",
                              "source_segment_ids": ["s0"]}]}),
        "milo": FakeAgent({"ticket_summary": {"project_key": "PROJ", "board_url": "u",
            "tickets": [{"key": "PROJ-1", "url": "https://j/PROJ-1"}],
            "unassigned_count": 0, "status": milo_overall},
            "milo_overall": milo_overall, "created": ["PROJ-1"]}),
        "dex": FakeAgent({"overall": "SENT",
            "per_target": [{"target": "sarah@acme.com", "status": "sent", "url": "m1"}]}),
        "vera": FakeAgent({"overall": "SENT",
            "per_target": [{"target": "#eng", "status": "sent", "url": "t1"}]}),
    }


async def _drain(graph, inp, config):
    """Run astream to exhaustion, collecting (mode, data) chunks. `inp` is the
    initial state on the first pass and a Command(resume=...) on the resume pass."""
    chunks = []
    async for mode, data in graph.astream(inp, config, stream_mode=["updates", "tasks"]):
        chunks.append((mode, data))
    return chunks


def _interrupt_values(chunks):
    """Pull the surfaced interrupt payload(s) out of the `updates` stream — the
    same {'__interrupt__': (Interrupt(...),)} chunk the server watches for."""
    values = []
    for mode, data in chunks:
        if mode == "updates" and isinstance(data, dict) and "__interrupt__" in data:
            values.extend(i.value for i in data["__interrupt__"])
    return values


def test_happy_path_end_to_end():
    agents = _agents()
    final = asyncio.run(build_graph(agents).ainvoke(_initial()))
    ivy_seen = agents["ivy"].seen["messages"][0]["content"]
    assert "transcript" in ivy_seen
    assert "roster" not in ivy_seen and "recipients" not in ivy_seen and "channels" not in ivy_seen
    assert final["owner_resolved"]["by_item_id"]["i1"] == "sarah@acme.com"
    assert final["unassigned_items"]["items"] == []
    assert "owner_claim" not in agents["milo"].seen["messages"][0]["content"]
    assert final["dex_status"]["overall"] == "SENT"
    assert final["vera_status"]["overall"] == "SENT"
    assert final["workflow_status"] == "COMPLETE"
    idem = final["idempotency_keys"]
    assert idem["jira"] and idem["gmail"] and idem["slack"]


def test_partial_milo_without_go_ahead_skips_dispatch():
    """PARTIAL Milo with no opt-in: the dispatch router SKIPS the fan-out (nothing
    is sent) and the run closes PARTIAL — with NO interrupt, because there is no
    approval gate anymore."""
    agents = _agents(milo_overall="PARTIAL")
    final = asyncio.run(build_graph(agents).ainvoke(_initial()))
    assert agents["dex"].seen is None and agents["vera"].seen is None
    assert "dex_status" not in final and "vera_status" not in final
    assert final["workflow_status"] == "PARTIAL"
    assert "Nothing dispatched" in final["report"]


def test_dispatch_never_interrupts():
    """The autonomous router must not park the run: even a held decision completes
    in one pass (the old gate would have interrupt()ed here)."""
    agents = _agents(milo_overall="PARTIAL")
    graph = build_graph(agents, checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "no-interrupt"}}
    chunks = asyncio.run(_drain(graph, _initial(), config))
    assert _interrupt_values(chunks) == []
    snap = asyncio.run(graph.aget_state(config))
    assert snap.next == ()
    assert snap.values["workflow_status"] == "PARTIAL"


def test_partial_go_ahead_dispatches_in_one_pass():
    """With the PARTIAL opt-in, the fan-out fires automatically in a SINGLE pass —
    the exact path the server now drives over one SSE request."""
    agents = _agents(milo_overall="PARTIAL")
    final = asyncio.run(build_graph(agents, partial_go_ahead=True).ainvoke(_initial()))
    assert agents["dex"].seen is not None and agents["vera"].seen is not None
    assert final["dex_status"]["overall"] == "SENT"
    assert final["vera_status"]["overall"] == "SENT"
    assert final["workflow_status"] == "COMPLETE"


def test_external_recipient_dispatches_without_approval():
    """An external recipient (domain differs from the organiser's) no longer holds
    anything: dispatch auto-approves it and the fan-out completes in one pass. The
    doc sharing is still widened to anyone_with_link (recorded, not asked)."""
    agents = _agents()  # Milo COMPLETE
    init = _initial()
    init["recipients"] = {"to": ["sarah@acme.com", "liaison@external.io"], "bcc": []}
    graph = build_graph(agents, checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "external"}}

    chunks = asyncio.run(_drain(graph, init, config))
    assert _interrupt_values(chunks) == [], "external distribution must not interrupt"
    final = asyncio.run(graph.aget_state(config)).values
    assert agents["dex"].seen is not None
    assert final["dex_status"]["overall"] == "SENT"
    assert final["workflow_status"] == "COMPLETE"


def test_empty_destinations_skip_dispatch():
    """No recipients and no channels: the fan-out is skipped and the run does not
    send anything, closing without a dex/vera status."""
    agents = _agents()
    init = _initial()
    init["recipients"] = {"to": [], "bcc": []}
    init["channels"] = []
    final = asyncio.run(build_graph(agents).ainvoke(init))
    assert agents["dex"].seen is None and agents["vera"].seen is None
    assert final["workflow_status"] == "HELD"


def test_unresolved_owner_becomes_unassigned():
    agents = _agents()
    agents["ivy"] = FakeAgent({"doc_url": "https://doc", "doc_sharing": "restricted",
        "action_items": [{"item_id": "i9", "task": "do the thing",
                          "owner_claim": "Ghost", "source_segment_ids": []}]})
    final = asyncio.run(build_graph(agents).ainvoke(_initial()))
    assert final["owner_resolved"]["by_item_id"]["i9"] is None
    assert final["unassigned_items"]["items"][0]["reason"] == "unresolved_claim"
