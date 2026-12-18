"""Typed pipeline state for Layla's orchestration graph.

state_schema.md rendered as executable types — the single source of truth the
graph's channels are built from and the payload/routing layers validate against.
Kept import-light (typing only) so it loads without LangGraph.

Reducers: keys are last-write-wins by default. `idempotency_keys` is written
incrementally across hops — and by Dex and Vera in parallel at step 5 — so it
carries a shallow-merge reducer to keep one branch from clobbering the other.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, TypedDict

# -- Status enums --------------------------------------------------------------
MiloOverall = Literal["COMPLETE", "PARTIAL", "HELD", "FAILED"]
# Final (post-delivery) statuses. DRAFT = the operator approved no email, so the
# drafts stay in Gmail unsent; SKIPPED = the operator approved no Slack message.
DexOverall = Literal["SENT", "PARTIAL", "DRAFT", "FAILED"]
VeraOverall = Literal["SENT", "PARTIAL", "SKIPPED", "FAILED"]
WorkflowStatus = Literal["COMPLETE", "PARTIAL", "FAILED"]
DocSharing = Literal["restricted", "domain", "anyone_with_link"]
RosterSource = Literal["calendar_invite", "bot_display_names"]


# -- Step 0: capture -----------------------------------------------------------
class Segment(TypedDict, total=False):
    segment_id: str
    speaker_label: str
    start_ms: int
    end_ms: int
    text: str


class Transcript(TypedDict, total=False):
    text: str
    segments: list[Segment]
    source: Literal["deepgram"]
    confidence: float


class Attendee(TypedDict, total=False):
    display_name: str
    email: str | None
    response_status: str | None
    present: bool
    joined_at: str | None
    left_at: str | None


class MeetingMetadata(TypedDict, total=False):
    meeting_id: str
    calendar_event_id: str | None
    title: str
    date: str
    started_at: str
    ended_at: str
    duration_minutes: int
    organiser_email: str | None
    conference_uri: str
    attendees: list[Attendee]


class RosterEntry(TypedDict, total=False):
    email: str | None
    display_name: str
    aliases: list[str]
    present: bool


class Roster(TypedDict, total=False):
    source: RosterSource
    entries: list[RosterEntry]


# -- Step 2: Ivy extraction ----------------------------------------------------
class ActionItem(TypedDict, total=False):
    item_id: str
    task: str
    owner_claim: str | None       # verbatim spoken name - UNTRUSTED, stripped before Milo
    priority_signal: str | None
    deadline_claim: str | None
    source_segment_ids: list[str]


class ActionItems(TypedDict, total=False):
    items: list[ActionItem]


# -- Step 2b: identity resolution (code, not model) ----------------------------
class OwnerResolved(TypedDict, total=False):
    by_item_id: dict[str, str | None]


class UnassignedItem(TypedDict, total=False):
    item_id: str
    task: str
    reason: Literal["no_owner_claim", "unresolved_claim"]


class UnassignedItems(TypedDict, total=False):
    items: list[UnassignedItem]


# -- Step 4: Milo ticketing ----------------------------------------------------
class Ticket(TypedDict, total=False):
    key: str
    url: str
    summary: str
    assignee_email: str | None
    priority: Literal["Critical", "High", "Medium", "Low"]
    priority_signal: str | None


class TicketSummary(TypedDict, total=False):
    project_key: str
    board_url: str
    tickets: list[Ticket]
    unassigned_count: int
    status: MiloOverall


class MiloStatus(TypedDict, total=False):
    overall: MiloOverall
    reason: str | None
    created: list[str]


# -- Step 5: fan-out destinations + per-agent status ---------------------------
class Recipients(TypedDict, total=False):
    to: list[str]
    bcc: list[str]


class Channel(TypedDict, total=False):
    target: str
    kind: Literal["channel", "dm"]


class PerTarget(TypedDict, total=False):
    target: str
    # drafted/ready = composed, awaiting approval; rejected = operator said no;
    # blocked = code refused it (not a confirmed destination); sent/failed = delivery.
    status: Literal["drafted", "ready", "sent", "failed", "rejected", "blocked"]
    url: str | None
    error: str | None


class AgentStatus(TypedDict, total=False):
    overall: str
    per_target: list[PerTarget]


# -- Step 5 compose -> approval -> deliver -------------------------------------
class OutboxItem(TypedDict, total=False):
    """One outgoing item shown to the operator for approval. Built by CODE
    (nodes.prepare_outbox): email previews are re-read from Gmail, never taken
    from a model's report, so the operator approves exactly what would be sent."""
    id: str                       # "email:<draft_id>" | "slack:<n>"
    kind: Literal["email", "slack"]
    target: str                   # email To address, or Slack "#channel" / "@user"
    # email
    draft_id: str
    to: list[str]
    cc: list[str]
    bcc: list[str]
    subject: str
    body: str
    external: bool                # any address outside the organiser's domain
    # slack
    slack_kind: Literal["channel", "dm"]
    text: str
    blocks: str
    slack_user_id: str | None
    thread_replies: list[dict]
    # verdict from code: a blocked item can never be approved or delivered
    blocked_reason: str | None


class Outbox(TypedDict, total=False):
    items: list[OutboxItem]
    doc_url: str
    doc_sharing: str
    required_doc_sharing: str     # what the destinations need to open the doc


class Approvals(TypedDict, total=False):
    approved: list[str]           # OutboxItem ids
    rejected: list[str]


class IdempotencyKeys(TypedDict, total=False):
    calendar: dict[str, Any]
    jira: dict[str, Any]
    gmail: dict[str, Any]
    slack: dict[str, Any]

def _merge_idempotency(left: dict | None, right: dict | None) -> dict:
    """Shallow-merge idempotency namespaces so parallel Dex/Vera writes coexist."""
    merged = dict(left or {})
    for ns, val in (right or {}).items():
        if isinstance(merged.get(ns), dict) and isinstance(val, dict):
            merged[ns] = {**merged[ns], **val}
        else:
            merged[ns] = val
    return merged


class LaylaState(TypedDict, total=False):
    # step 0 - capture
    meeting_metadata: MeetingMetadata
    transcript: Transcript
    roster: Roster
    # step 2 - Ivy
    action_items: ActionItems
    doc_url: str
    doc_sharing: DocSharing
    # step 2b - identity resolution (code)
    owner_resolved: OwnerResolved
    unassigned_items: UnassignedItems
    # step 4 - Milo
    ticket_summary: TicketSummary
    milo_status: MiloStatus
    # step 5 - fan-out targets
    recipients: Recipients
    channels: list[Channel]
    # step 6 - close
    dex_status: AgentStatus
    vera_status: AgentStatus
    # step 5 - compose results (pre-approval), the outbox, and the operator decision
    email_drafts: list[dict]
    slack_messages: list[dict]
    outbox: Outbox
    approvals: Approvals
    workflow_status: WorkflowStatus
    report: str
    # orchestration bookkeeping
    operator_profile: dict[str, Any]
    current_step: str
    idempotency_keys: Annotated[IdempotencyKeys, _merge_idempotency]
