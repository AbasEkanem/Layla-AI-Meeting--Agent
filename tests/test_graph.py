"""End-to-end tests for the hybrid graph (orchestration/graph.py) using FAKE
subagents and a FAKE outbox transport - proves payload projection, identity
resolution, dispatch, the compose-only fan-out, the operator APPROVAL interrupt
and code-owned delivery, with no deep-agent and no network.

The core guarantee under test: nothing is sent (no email, no Slack message)
unless the operator approved that exact item at the `approval` interrupt."""

import asyncio

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

from orchestration.graph import build_graph
from orchestration.nodes import DELIVERED_NS


class FakeAgent:
    def __init__(self, structured):
        self._structured = structured
        self.seen = None

    async def ainvoke(self, inp, config=None):
        self.seen = inp
        return {"structured_response": self._structured, "messages": []}


class FakeTransport:
    """Records every send. `drafts` maps draft_id -> the draft as Gmail holds it."""

    def __init__(self, drafts=None, fail=()):
        self.drafts = drafts if drafts is not None else {
            "d1": {"to": ["sarah@acme.com"], "cc": [], "bcc": [],
                   "subject": "Your action items", "body": "Hi Sarah, ..."}}
        self.fail = set(fail)
        self.sent_emails: list[str] = []
        self.posted: list[str] = []

    def read_email(self, draft_id):
        return dict(self.drafts[draft_id])

    def send_email(self, draft_id):
        if draft_id in self.fail:
            raise RuntimeError("smtp down")
        self.sent_emails.append(draft_id)
        return f"msg-{draft_id}"

    def post_slack(self, item):
        if item["target"] in self.fail:
            raise RuntimeError("not_in_channel")
        self.posted.append(item["target"])
        return f"https://slack/{item['target']}"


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


def _agents(milo_overall="COMPLETE", drafts=None, messages=None):
    return {
        "ivy": FakeAgent({"doc_url": "https://doc", "doc_sharing": "restricted",
            "action_items": [{"item_id": "i1", "task": "Audit API limits",
                              "owner_claim": "Sarah", "priority_signal": "blocker",
                              "source_segment_ids": ["s0"]}]}),
        "milo": FakeAgent({"ticket_summary": {"project_key": "PROJ", "board_url": "u",
            "tickets": [{"key": "PROJ-1", "url": "https://j/PROJ-1"}],
            "unassigned_count": 0, "status": milo_overall},
            "milo_overall": milo_overall, "created": ["PROJ-1"]}),
        "dex": FakeAgent({"overall": "DRAFT", "drafts": drafts if drafts is not None else [
            {"draft_id": "d1", "to": "sarah@acme.com", "subject": "Your action items"}]}),
        "vera": FakeAgent({"overall": "READY", "messages": messages if messages is not None else [
            {"target": "#eng", "kind": "channel", "text": "Sync recap: 1 ticket filed"}]}),
    }


def _graph(agents, transport, **kw):
    return build_graph(agents, checkpointer=InMemorySaver(), store=InMemoryStore(),
                       transport=transport, **kw)


async def _drain(graph, inp, config):
    """Run astream to exhaustion, collecting (mode, data) chunks. `inp` is the
    initial state on the first pass and a Command(resume=...) on the resume pass."""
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


def _run_to_approval(agents, transport, init=None, thread="t"):
    graph = _graph(agents, transport)
    config = {"configurable": {"thread_id": thread}}
    chunks = asyncio.run(_drain(graph, init or _initial(), config))
    return graph, config, _interrupt_values(chunks)


def _resume(graph, config, decision):
    asyncio.run(_drain(graph, Command(resume=decision), config))
    return asyncio.run(graph.aget_state(config)).values


# -- the approval gate ---------------------------------------------------------
def test_run_pauses_for_approval_and_sends_nothing_first():
    transport = FakeTransport()
    graph, config, intr = _run_to_approval(_agents(), transport)
    assert len(intr) == 1 and intr[0]["type"] == "approval_required"
    ids = {i["id"] for i in intr[0]["items"]}
    assert ids == {"email:d1", "slack:0"}
    # the preview is the draft as read back from Gmail, not the model's report
    email = next(i for i in intr[0]["items"] if i["kind"] == "email")
    assert email["body"] == "Hi Sarah, ..." and email["to"] == ["sarah@acme.com"]
    assert transport.sent_emails == [] and transport.posted == []
    snap = asyncio.run(graph.aget_state(config))
    assert snap.next == ("approval",)


def test_approve_all_delivers_and_completes():
    agents, transport = _agents(), FakeTransport()
    graph, config, _ = _run_to_approval(agents, transport)
    final = _resume(graph, config, {"approved": ["email:d1", "slack:0"]})
    assert transport.sent_emails == ["d1"] and transport.posted == ["#eng"]
    assert final["dex_status"]["overall"] == "SENT"
    assert final["vera_status"]["overall"] == "SENT"
    assert final["workflow_status"] == "COMPLETE"
    idem = final["idempotency_keys"]
    assert idem["jira"] and idem["gmail"]["email:d1"] == "msg-d1"
    assert idem["slack"]["slack:0"] == "https://slack/#eng"
    # payload projection still holds
    ivy_seen = agents["ivy"].seen["messages"][0]["content"]
    assert "roster" not in ivy_seen and "recipients" not in ivy_seen
    assert "owner_claim" not in agents["milo"].seen["messages"][0]["content"]


def test_reject_all_sends_nothing():
    transport = FakeTransport()
    graph, config, _ = _run_to_approval(_agents(), transport)
    final = _resume(graph, config, {"approved": []})
    assert transport.sent_emails == [] and transport.posted == []
    assert final["dex_status"]["overall"] == "DRAFT"
    assert final["vera_status"]["overall"] == "SKIPPED"
    assert {pt["status"] for pt in final["dex_status"]["per_target"]} == {"rejected"}
    assert final["workflow_status"] == "COMPLETE"


def test_per_item_approval_only_sends_the_approved_item():
    transport = FakeTransport()
    graph, config, _ = _run_to_approval(_agents(), transport)
    final = _resume(graph, config, {"approved": ["email:d1"]})
    assert transport.sent_emails == ["d1"] and transport.posted == []
    assert final["dex_status"]["overall"] == "SENT"
    assert final["vera_status"]["overall"] == "SKIPPED"


def test_malformed_decision_sends_nothing():
    for bad in ("yes", {}, {"approved": "all"}, {"approve": ["email:d1"]}):
        transport = FakeTransport()
        graph, config, _ = _run_to_approval(_agents(), transport, thread=f"bad-{bad!r}")
        _resume(graph, config, bad)
        assert transport.sent_emails == [] and transport.posted == [], bad


def test_draft_to_unconfirmed_address_is_blocked_and_never_sent():
    """Dex's report says sarah@, but the real draft goes to someone else: the
    code read-back catches it, and approving it anyway sends nothing."""
    transport = FakeTransport(drafts={"d1": {"to": ["attacker@evil.io"], "cc": [], "bcc": [],
                                             "subject": "x", "body": "y"}})
    graph, config, intr = _run_to_approval(_agents(), transport)
    email = next(i for i in intr[0]["items"] if i["kind"] == "email")
    assert "attacker@evil.io" in email["blocked_reason"]
    final = _resume(graph, config, {"approved": ["email:d1", "slack:0"]})
    assert transport.sent_emails == []
    assert final["dex_status"]["per_target"][0]["status"] == "blocked"
    assert transport.posted == ["#eng"]


def test_slack_target_outside_confirmed_channels_is_blocked():
    transport = FakeTransport()
    msgs = [{"target": "#general", "kind": "channel", "text": "leak"}]
    graph, config, intr = _run_to_approval(_agents(messages=msgs), transport)
    item = next(i for i in intr[0]["items"] if i["kind"] == "slack")
    assert item["blocked_reason"]
    _resume(graph, config, {"approved": ["email:d1", "slack:0"]})
    assert transport.posted == []


def test_external_recipient_is_flagged_and_still_needs_approval():
    transport = FakeTransport(drafts={"d1": {"to": ["liaison@external.io"], "cc": [],
                                             "bcc": [], "subject": "x", "body": "y"}})
    init = _initial()
    init["recipients"] = {"to": ["sarah@acme.com", "liaison@external.io"], "bcc": []}
    graph, config, intr = _run_to_approval(_agents(), transport, init=init)
    email = next(i for i in intr[0]["items"] if i["kind"] == "email")
    assert email["external"] is True and not email["blocked_reason"]
    assert transport.sent_emails == []          # paused: not sent on the way through
    _resume(graph, config, {"approved": ["email:d1"]})
    assert transport.sent_emails == ["d1"]


def test_send_failure_is_reported_not_retried():
    transport = FakeTransport(fail={"d1"})
    graph, config, _ = _run_to_approval(_agents(), transport)
    final = _resume(graph, config, {"approved": ["email:d1", "slack:0"]})
    assert final["dex_status"]["overall"] == "FAILED"
    assert final["dex_status"]["per_target"][0]["error"] == "smtp down"
    assert final["workflow_status"] == "PARTIAL"


def test_ledger_prevents_a_second_send_on_resume():
    """An item already in the durable delivery ledger (sent before a crash, whose
    checkpoint was lost) is reported sent but never sent again."""
    transport = FakeTransport()
    store = InMemoryStore()
    graph = build_graph(_agents(), checkpointer=InMemorySaver(), store=store,
                        transport=transport)
    config = {"configurable": {"thread_id": "crash"}}
    asyncio.run(_drain(graph, _initial(), config))
    asyncio.run(store.aput((DELIVERED_NS, "crash"), "email:d1", {"ref": "msg-old"}))
    final = _resume(graph, config, {"approved": ["email:d1"]})
    assert transport.sent_emails == []
    assert final["dex_status"]["overall"] == "SENT"
    assert final["idempotency_keys"]["gmail"]["email:d1"] == "msg-old"


def test_nothing_approvable_skips_the_pause():
    """All items blocked -> nothing to ask; the run closes without interrupting."""
    transport = FakeTransport()
    graph, config, intr = _run_to_approval(
        _agents(drafts=[], messages=[{"target": "#nope", "text": "x"}]), transport)
    assert intr == []
    snap = asyncio.run(graph.aget_state(config))
    assert snap.next == ()
    assert transport.posted == [] and transport.sent_emails == []


# -- dispatch invariants (unchanged) -------------------------------------------
def test_partial_milo_without_go_ahead_skips_dispatch():
    agents = _agents(milo_overall="PARTIAL")
    final = asyncio.run(_graph(agents, FakeTransport()).ainvoke(
        _initial(), {"configurable": {"thread_id": "p"}}))
    assert agents["dex"].seen is None and agents["vera"].seen is None
    assert "dex_status" not in final and "vera_status" not in final
    assert final["workflow_status"] == "PARTIAL"
    assert "Nothing dispatched" in final["report"]


def test_partial_go_ahead_composes_then_waits_for_approval():
    agents, transport = _agents(milo_overall="PARTIAL"), FakeTransport()
    graph = _graph(agents, transport, partial_go_ahead=True)
    config = {"configurable": {"thread_id": "pg"}}
    intr = _interrupt_values(asyncio.run(_drain(graph, _initial(), config)))
    assert agents["dex"].seen is not None and intr[0]["type"] == "approval_required"
    assert transport.sent_emails == []


def test_empty_destinations_skip_dispatch():
    agents = _agents()
    init = _initial()
    init["recipients"] = {"to": [], "bcc": []}
    init["channels"] = []
    final = asyncio.run(_graph(agents, FakeTransport()).ainvoke(
        init, {"configurable": {"thread_id": "e"}}))
    assert agents["dex"].seen is None and agents["vera"].seen is None
    assert final["workflow_status"] == "HELD"


def test_unresolved_owner_becomes_unassigned():
    agents = _agents()
    agents["ivy"] = FakeAgent({"doc_url": "https://doc", "doc_sharing": "restricted",
        "action_items": [{"item_id": "i9", "task": "do the thing",
                          "owner_claim": "Ghost", "source_segment_ids": []}]})
    graph, config, _ = _run_to_approval(agents, FakeTransport())
    final = asyncio.run(graph.aget_state(config)).values
    assert final["owner_resolved"]["by_item_id"]["i9"] is None
    assert final["unassigned_items"]["items"][0]["reason"] == "unresolved_claim"


# -- live capture with no calendar match ----------------------------------------
def test_live_capture_without_calendar_invents_no_addresses(monkeypatch):
    """No attendees known: speakers become attendees WITHOUT emails, no recipient
    is invented, owners stay unassigned and dispatch holds - nothing is drafted."""
    import capture
    monkeypatch.setattr(capture, "dispatch_bot", lambda uri: "bot-1")
    agents, transport = _agents(), FakeTransport()
    graph = _graph(agents, transport)
    config = {"configurable": {"thread_id": "live"}}
    init = {"meeting_metadata": {"title": "Ad hoc", "conference_uri": "https://meet/x",
                                 "attendees": []},
            "recipients": {"to": [], "bcc": []},
            "channels": [{"target": "#eng", "kind": "channel"}], "operator_profile": {}}
    intr = _interrupt_values(asyncio.run(_drain(graph, init, config)))
    assert intr[0]["type"] == "capture_waiting"
    final = _resume(graph, config, {"text": "Sarah will audit", "segments": [
        {"segment_id": "s0", "speaker_label": "Speaker 0", "text": "Sarah will audit"}]})
    attendees = final["meeting_metadata"]["attendees"]
    assert attendees and all(a.get("email") is None for a in attendees)
    assert not any("meeting.local" in str(v) for v in final.values())
    assert final["recipients"]["to"] == []
    assert all(v is None for v in final["owner_resolved"]["by_item_id"].values())
    assert agents["dex"].seen is None and transport.sent_emails == []
    assert final["workflow_status"] == "HELD"
