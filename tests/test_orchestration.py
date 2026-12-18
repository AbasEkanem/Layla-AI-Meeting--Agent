"""Tests for the deterministic orchestration core: payload projection/enforcement
(payloads.py) and the fan-out gate + status mapping (routing.py). Pure logic -
no LangGraph, no network."""

import pytest

from orchestration.payloads import (
    PayloadContractError,
    build_dex_payload,
    build_ivy_payload,
    build_milo_payload,
    build_vera_payload,
)
from orchestration.routing import fanout_gate, required_doc_sharing, workflow_status


def _base_state():
    return {
        "transcript": {"text": "we shipped it", "source": "deepgram",
                       "segments": [{"segment_id": "seg-0", "text": "we shipped it"}]},
        "meeting_metadata": {"title": "Sync", "organiser_email": "lead@acme.com",
                             "attendees": [{"display_name": "A", "email": "a@acme.com"}]},
        "action_items": {"items": [
            {"item_id": "i1", "task": "Audit API limits", "owner_claim": "Sarah",
             "priority_signal": "blocker", "source_segment_ids": ["seg-0"]},
        ]},
        "doc_url": "https://docs.google.com/document/d/abc",
        "owner_resolved": {"by_item_id": {"i1": "sarah@acme.com"}},
        "unassigned_items": {"items": []},
        "ticket_summary": {"project_key": "PROJ", "board_url": "u", "tickets": [],
                           "unassigned_count": 0, "status": "COMPLETE"},
        "milo_status": {"overall": "COMPLETE", "created": ["PROJ-1"]},
        "recipients": {"to": ["a@acme.com"], "bcc": []},
        "channels": [{"target": "#eng", "kind": "channel"}],
    }


# -- state module imports + reducer --------------------------------------------
def test_state_module_imports_and_merges():
    from orchestration import state as st
    merged = st._merge_idempotency(
        {"jira": {"i1": "PROJ-1"}}, {"jira": {"i2": "PROJ-2"}, "slack": {"c": "ts"}}
    )
    assert merged["jira"] == {"i1": "PROJ-1", "i2": "PROJ-2"}
    assert merged["slack"] == {"c": "ts"}
    assert "LaylaState" in dir(st)


# -- payloads: Ivy -------------------------------------------------------------
def test_ivy_payload_is_only_transcript_and_metadata():
    assert set(build_ivy_payload(_base_state())) == {"transcript", "meeting_metadata"}


def test_ivy_payload_aborts_on_empty_transcript():
    s = _base_state(); s["transcript"] = {"text": "  ", "segments": []}
    with pytest.raises(PayloadContractError):
        build_ivy_payload(s)


def test_ivy_payload_aborts_on_empty_attendees():
    s = _base_state(); s["meeting_metadata"] = {"title": "x", "attendees": []}
    with pytest.raises(PayloadContractError):
        build_ivy_payload(s)


# -- payloads: Milo - owner_claim must never cross -----------------------------
def test_milo_payload_strips_owner_claim():
    p = build_milo_payload(_base_state())
    for item in p["action_items"]["items"]:
        assert "owner_claim" not in item
    assert p["owner_resolved"]["by_item_id"]["i1"] == "sarah@acme.com"
    assert p["doc_url"]


def test_milo_payload_requires_doc_url():
    s = _base_state(); s["doc_url"] = ""
    with pytest.raises(PayloadContractError):
        build_milo_payload(s)


def test_milo_payload_requires_owner_resolved():
    s = _base_state(); s["owner_resolved"] = {}
    with pytest.raises(PayloadContractError):
        build_milo_payload(s)


# -- payloads: Dex/Vera destinations kept apart --------------------------------
def test_dex_gets_recipients_not_channels():
    p = build_dex_payload(_base_state())
    assert "recipients" in p and "channels" not in p


def test_vera_gets_channels_not_recipients():
    p = build_vera_payload(_base_state())
    assert "channels" in p and "recipients" not in p


def test_fanout_payloads_never_carry_transcript_or_roster():
    s = _base_state()
    for build in (build_dex_payload, build_vera_payload):
        p = build(s)
        assert "transcript" not in p and "roster" not in p


# -- routing: gate -------------------------------------------------------------
def test_gate_ready_on_complete_internal():
    g = fanout_gate(_base_state())
    assert g["ready"] is True and g["required_doc_sharing"] == "domain"


def test_gate_holds_when_milo_not_complete():
    s = _base_state(); s["milo_status"] = {"overall": "HELD", "reason": "ambiguous project"}
    g = fanout_gate(s)
    assert g["ready"] is False and any("milo_status" in h for h in g["holds"])


def test_gate_partial_needs_go_ahead():
    s = _base_state(); s["milo_status"] = {"overall": "PARTIAL"}
    assert fanout_gate(s)["ready"] is False
    assert fanout_gate(s, partial_go_ahead=True)["ready"] is True


def test_gate_holds_on_empty_recipients_or_channels():
    s = _base_state(); s["recipients"] = {"to": [], "bcc": []}
    assert fanout_gate(s)["ready"] is False
    s = _base_state(); s["channels"] = []
    assert fanout_gate(s)["ready"] is False


def test_gate_holds_on_external_recipient_without_approval():
    s = _base_state(); s["recipients"] = {"to": ["outsider@other.com"], "bcc": []}
    g = fanout_gate(s)
    assert g["ready"] is False and g["required_doc_sharing"] == "anyone_with_link"
    assert fanout_gate(s, external_approved=True)["ready"] is True


# -- routing: doc_sharing + status map -----------------------------------------
def test_required_doc_sharing_levels():
    assert required_doc_sharing({"to": []}, [], None)["level"] == "restricted"
    assert required_doc_sharing({"to": ["a@acme.com"]}, [], "lead@acme.com")["level"] == "domain"
    assert required_doc_sharing({"to": ["x@ext.com"]}, [], "lead@acme.com")["level"] == "anyone_with_link"


@pytest.mark.parametrize("dex,vera,expected", [
    ("SENT", "SENT", "COMPLETE"),
    ("DRAFT", "SENT", "COMPLETE"),
    ("SENT", "PARTIAL", "PARTIAL"),
    ("DRAFT", "FAILED", "PARTIAL"),
    ("FAILED", "SENT", "PARTIAL"),
    ("FAILED", "PARTIAL", "FAILED"),
    ("FAILED", "FAILED", "FAILED"),
])
def test_workflow_status_table(dex, vera, expected):
    assert workflow_status(dex, vera) == expected
