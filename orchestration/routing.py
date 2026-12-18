"""Deterministic dispatch rules and status mapping - the flow decisions in code.

fanout_gate() evaluates the step-5 preconditions from routing_map.md before
Dex/Vera may compose; dispatch_decision() is the variant the graph's `dispatch`
node uses (a broken run - Milo not COMPLETE, or no destinations - is not
dispatched; external distribution is decided per item at the approval node).
required_doc_sharing() computes the doc-widening the destinations demand;
workflow_status() is the step-6 status table. None of these are left to model
judgment - they are the invariants the hybrid skeleton owns.
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from typing import Any, TypedDict


class GateDecision(TypedDict):
    ready: bool
    holds: list[str]
    required_doc_sharing: str


def _domain(email: str | None) -> str:
    if not email or "@" not in email:
        return ""
    return email.rsplit("@", 1)[-1].lower()


def required_doc_sharing(
    recipients: Mapping[str, Any] | None,
    channels: Sequence[Mapping[str, Any]] | None,
    organiser_email: str | None,
) -> dict:
    """Compute the doc_sharing level the broadest destination demands.

    Returns {"level", "external_approval_required"}. An external email recipient
    (domain differs from the organiser's) demands `anyone_with_link` and explicit
    approval. Otherwise any real destination demands `domain`; nothing demands
    `restricted`. Public-vs-private channel is not representable in the Channel
    schema (kind is channel|dm), so a channel is treated as at-least internal.
    """
    recips = recipients or {}
    addresses = list(recips.get("to", []) or []) + list(recips.get("bcc", []) or [])
    chans = list(channels or [])
    org_domain = _domain(organiser_email)

    external = any(
        _domain(addr) and org_domain and _domain(addr) != org_domain for addr in addresses
    )
    if external:
        return {"level": "anyone_with_link", "external_approval_required": True}
    if addresses or chans:
        return {"level": "domain", "external_approval_required": False}
    return {"level": "restricted", "external_approval_required": False}


def fanout_gate(
    state: Mapping[str, Any],
    *,
    partial_go_ahead: bool = False,
    external_approved: bool = False,
) -> GateDecision:
    """Return whether Dex || Vera may fire, and why not if they may not.

    Preconditions (routing_map.md step 5): Milo COMPLETE (or PARTIAL with the
    operator's explicit go-ahead); recipients non-empty; channels non-empty; and
    any external distribution explicitly approved.
    """
    holds: list[str] = []

    overall = (state.get("milo_status") or {}).get("overall")
    if overall == "COMPLETE":
        pass
    elif overall == "PARTIAL" and partial_go_ahead:
        pass
    else:
        holds.append(
            f"milo_status.overall={overall!r} (need COMPLETE, or PARTIAL with go-ahead)"
        )

    recips = state.get("recipients") or {}
    if not (recips.get("to") or recips.get("bcc")):
        holds.append("recipients empty (a destination must be confirmed, not inferred)")
    if not (state.get("channels") or []):
        holds.append("channels empty (a destination must be confirmed, not inferred)")

    sharing = required_doc_sharing(
        recips, state.get("channels"), (state.get("meeting_metadata") or {}).get("organiser_email")
    )
    if sharing["external_approval_required"] and not external_approved:
        holds.append(
            f"distribution reaches an external recipient - needs {sharing['level']} "
            "sharing with explicit approval"
        )

    return {"ready": not holds, "holds": holds, "required_doc_sharing": sharing["level"]}


# -- Dispatch: may Dex || Vera start COMPOSING? ---------------------------------
# `dispatch_decision` keeps the two invariants that protect the fan-out from
# running on broken data - Milo must have COMPLETED, and there must be somewhere
# to send. It does not hold on external recipients because nothing is sent at
# this point: Dex and Vera only compose, and every email / Slack message
# (external ones flagged) is then approved item-by-item by the operator at the
# graph's `approval` interrupt before code delivers it.
def dispatch_decision(
    state: Mapping[str, Any],
    *,
    partial_go_ahead: bool | None = None,
) -> GateDecision:
    """Whether Dex || Vera may start composing.

    Blocks only on the structural invariants: Milo COMPLETE (or PARTIAL when
    `LAYLA_PARTIAL_DISPATCH`/explicit go-ahead opts in), and recipients and
    channels both present. External distribution is not decided here: the
    operator approves (or rejects) each outgoing item at the `approval` node.
    """
    if partial_go_ahead is None:
        partial_go_ahead = os.getenv("LAYLA_PARTIAL_DISPATCH", "").strip().lower() in (
            "1", "true", "yes", "on",
        )
    return fanout_gate(state, partial_go_ahead=partial_go_ahead, external_approved=True)


# -- Step 6 -> close -----------------------------------------------------------
def workflow_status(dex_overall: str | None, vera_overall: str | None) -> str:
    """Map the FINAL (post-delivery) Dex + Vera statuses to the workflow status.

    An operator's "don't send" is a decision, not a failure: Dex DRAFT (no email
    approved, drafts left unsent) and Vera SKIPPED (no Slack message approved)
    count as success. PARTIAL means some approved items went out and some failed."""
    dex_ok = dex_overall in ("SENT", "DRAFT")
    vera_ok = vera_overall in ("SENT", "SKIPPED")
    if dex_ok and vera_ok:
        return "COMPLETE"
    if dex_ok and vera_overall in ("PARTIAL", "FAILED"):
        return "PARTIAL"
    if dex_overall in ("FAILED", "PARTIAL") and vera_ok:
        return "PARTIAL"
    if dex_overall == "PARTIAL":
        return "PARTIAL"
    return "FAILED"
