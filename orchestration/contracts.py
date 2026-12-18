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
    target: str
    status: Literal["sent", "failed"]
    url: str | None = None
    error: str | None = None


class DexResult(BaseModel):
    """Step 5a -> dex_status (DRAFT counts as success)."""
    overall: Literal["SENT", "DRAFT", "FAILED"]
    per_target: list[PerTargetOut] = Field(default_factory=list)


class VeraResult(BaseModel):
    """Step 5b -> vera_status (PARTIAL if any confirmed channel fails)."""
    overall: Literal["SENT", "PARTIAL", "FAILED"]
    per_target: list[PerTargetOut] = Field(default_factory=list)
