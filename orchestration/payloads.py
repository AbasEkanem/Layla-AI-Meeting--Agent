"""Per-hop payload builders — the Select + Isolate enforcement layer.

routing_map.md fixes exactly which fields each subagent may receive. These
builders PROJECT only those fields out of the pipeline state and then assert the
forbidden ones are absent — a hard raise (PayloadContractError), never a warning,
because a leaked `transcript` or `owner_claim` is a trust-model breach, not a
cosmetic bug. `owner_claim` is stripped from every action item before Milo, and
`recipients`/`channels` are kept apart so neither Dex nor Vera sees the other's
destinations.
"""

from __future__ import annotations

import os
from collections.abc import Iterator, Mapping, Sequence
from typing import Any

State = Mapping[str, Any]


class PayloadContractError(RuntimeError):
    """A payload violated routing_map.md — a forbidden field leaked or a
    precondition for the hop was not met. Raised, never warned."""


# Forbidden key names per hop (routing_map.md "Never send" rows). Checked by name
# anywhere in the projected structure, so a nested `owner_claim` cannot slip by.
_IVY_FORBIDDEN = frozenset({"roster", "owner_resolved", "owner_claim",
                            "ticket_summary", "recipients", "channels", "project_key"})
_MILO_FORBIDDEN = frozenset({"transcript", "parsed_transcript", "owner_claim",
                             "meeting_metadata", "recipients", "channels", "roster"})
_DEX_FORBIDDEN = frozenset({"transcript", "parsed_transcript", "owner_claim",
                            "roster", "channels"})
_VERA_FORBIDDEN = frozenset({"transcript", "parsed_transcript", "owner_claim",
                             "roster", "recipients"})


def _iter_keys(obj: Any) -> Iterator[str]:
    """Yield every dict key anywhere in a nested dict/list structure."""
    if isinstance(obj, Mapping):
        for key, val in obj.items():
            yield key
            yield from _iter_keys(val)
    elif isinstance(obj, (list, tuple)):
        for val in obj:
            yield from _iter_keys(val)


def _assert_absent(payload: Mapping[str, Any], forbidden: frozenset[str], *, hop: str) -> None:
    present = sorted({k for k in _iter_keys(payload) if k in forbidden})
    if present:
        raise PayloadContractError(
            f"{hop}: forbidden field(s) present in payload: {present}. "
            "routing_map.md forbids these at this boundary."
        )


# -- Step 1 -> Ivy -------------------------------------------------------------
def build_ivy_payload(state: State) -> dict:
    """Ivy receives the transcript + meeting_metadata, and nothing else."""
    transcript = dict(state.get("transcript") or {})
    meta = dict(state.get("meeting_metadata") or {})
    if not str(transcript.get("text") or "").strip():
        raise PayloadContractError(
            "step1/ivy: transcript.text is empty - abort at step 1, Ivy is not dispatched."
        )
    if not meta.get("attendees"):
        raise PayloadContractError("step1/ivy: meeting_metadata.attendees is empty.")
    payload = {"transcript": transcript, "meeting_metadata": meta}
    _assert_absent(payload, _IVY_FORBIDDEN, hop="step1/ivy")
    return payload


# -- Step 3 -> Milo ------------------------------------------------------------
def _strip_owner_claims(action_items: Mapping[str, Any] | None) -> dict:
    """Return action_items with `owner_claim` removed from every item."""
    items = []
    for item in (action_items or {}).get("items", []):
        items.append({k: v for k, v in item.items() if k != "owner_claim"})
    return {"items": items}


def build_milo_payload(state: State) -> dict:
    """Milo receives action items (owner_claim stripped), the resolved owners,
    the unassigned list, and the doc URL. Never the transcript or a raw claim."""
    owner_resolved = dict(state.get("owner_resolved") or {})
    doc_url = str(state.get("doc_url") or "")
    if not doc_url:
        raise PayloadContractError("step3/milo: doc_url missing - Ivy (step 2) is not complete.")
    if "by_item_id" not in owner_resolved:
        raise PayloadContractError("step3/milo: owner_resolved not built - step 2b was skipped.")
    payload = {
        "action_items": _strip_owner_claims(state.get("action_items")),
        "owner_resolved": owner_resolved,
        "unassigned_items": dict(state.get("unassigned_items") or {"items": []}),
        "doc_url": doc_url,
    }
    # Hand Milo the operator-confirmed Jira project so it need not guess one (C7).
    # The model can't read JIRA_DEFAULT_PROJECT (an env var), so surface it (or an
    # explicit state override) here; without it Milo correctly HOLDS as ambiguous.
    project_key = str(state.get("project_key") or os.getenv("JIRA_DEFAULT_PROJECT", "")).strip()
    if project_key:
        payload["project_key"] = project_key
    _assert_absent(payload, _MILO_FORBIDDEN, hop="step3/milo")
    return payload


# -- Step 5 -> Dex || Vera -----------------------------------------------------
def _fanout_common(state: State) -> dict:
    return {
        "ticket_summary": dict(state.get("ticket_summary") or {}),
        "doc_url": str(state.get("doc_url") or ""),
        "meeting_metadata": dict(state.get("meeting_metadata") or {}),
        "unassigned_items": dict(state.get("unassigned_items") or {"items": []}),
    }


def build_dex_payload(state: State) -> dict:
    """Dex gets the fan-out common payload + recipients. Never channels."""
    payload = _fanout_common(state)
    payload["recipients"] = dict(state.get("recipients") or {"to": [], "bcc": []})
    _assert_absent(payload, _DEX_FORBIDDEN, hop="step5/dex")
    return payload


def build_vera_payload(state: State) -> dict:
    """Vera gets the fan-out common payload + channels. Never recipients."""
    payload = _fanout_common(state)
    payload["channels"] = list(state.get("channels") or [])
    _assert_absent(payload, _VERA_FORBIDDEN, hop="step5/vera")
    return payload
