"""Structured return contracts for the four subagents (deepagents response_format).

The hybrid skeleton reads typed output, not prose: each subagent is compiled with
one of these as its response_format, so `structured_response` comes back as a
validated object the graph nodes map straight into LaylaState. These mirror the
output rows of state_schema.md; the human-readable "## Output" report in each
prompt.md is still emitted as the final message, but the machine contract is here.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ActionItemOut(BaseModel):
    item_id: str
    task: str
    owner_claim: str | None = None          # UNTRUSTED, resolved/stripped downstream
    priority_signal: str | None = None
    deadline_claim: str | None = None
    source_segment_ids: list[str] = Field(default_factory=list)


class IvyResult(BaseModel):
    """Step 1 -> action_items + doc_url + doc_sharing."""
    doc_url: str
    doc_sharing: Literal["restricted", "domain", "anyone_with_link"] = "restricted"
    action_items: list[ActionItemOut] = Field(default_factory=list)


class TicketOut(BaseModel):
    key: str
    url: str = ""
    summary: str = ""
    assignee_email: str | None = None
    priority: str | None = None
    priority_signal: str | None = None


class TicketSummaryOut(BaseModel):
    project_key: str = ""
    board_url: str = ""
    tickets: list[TicketOut] = Field(default_factory=list)
    unassigned_count: int = 0
    status: Literal["COMPLETE", "PARTIAL", "HELD", "FAILED"] = "COMPLETE"


class MiloResult(BaseModel):
    """Step 3/4 -> ticket_summary + milo_status (kept separate: on HELD/FAILED
    there may be no ticket_summary at all)."""
    ticket_summary: TicketSummaryOut = Field(default_factory=TicketSummaryOut)
    milo_overall: Literal["COMPLETE", "PARTIAL", "HELD", "FAILED"]
    milo_reason: str | None = None
    created: list[str] = Field(default_factory=list)


class PerTargetOut(BaseModel):
    """A target the worker could NOT prepare (compose-time failure). Successful
    targets are reported as drafts / messages below, never as `sent`: neither
    worker can send anything."""
    target: str
    status: Literal["failed"] = "failed"
    url: str | None = None
    error: str | None = None


# -- Step 5 is COMPOSE-ONLY ----------------------------------------------------
# Dex and Vera hold no tool that sends. They prepare the outgoing items; the
# graph's code nodes (prepare_outbox -> approval -> deliver) show every item to
# the operator, and only the ones the operator approves are delivered - by code,
# not by a model. See orchestration/outbox.py.

class EmailDraftOut(BaseModel):
    """One Gmail draft Dex created. Only `draft_id` is trusted for delivery: the
    preview the operator approves is re-read from Gmail by code, so what is shown
    is exactly what would be sent, whatever the model reports here."""
    draft_id: str
    to: str
    subject: str = ""


class DexResult(BaseModel):
    """Step 5a -> drafts awaiting operator approval. Dex never sends."""
    overall: Literal["DRAFT", "FAILED"]
    drafts: list[EmailDraftOut] = Field(default_factory=list)
    per_target: list[PerTargetOut] = Field(default_factory=list)


class SlackReplyOut(BaseModel):
    """A thread reply to post under the parent message (long content split)."""
    text: str
    blocks: str = ""                 # JSON string of Block Kit blocks, may be empty


class SlackMessageOut(BaseModel):
    """One Slack message Vera composed (NOT posted). `target` must be one of the
    confirmed `channels` - anything else is blocked by code before approval."""
    target: str                      # e.g. "#eng" or "@priya", as given in `channels`
    kind: Literal["channel", "dm"] = "channel"
    text: str                        # fallback / DM text - what the operator reads
    blocks: str = ""                 # JSON string of Block Kit blocks (channel posts)
    slack_user_id: str | None = None # DM only: resolved via lookup_slack_user_by_email
    thread_replies: list[SlackReplyOut] = Field(default_factory=list)


class VeraResult(BaseModel):
    """Step 5b -> Slack messages awaiting operator approval. Vera never posts."""
    overall: Literal["READY", "FAILED"]
    messages: list[SlackMessageOut] = Field(default_factory=list)
    per_target: list[PerTargetOut] = Field(default_factory=list)
