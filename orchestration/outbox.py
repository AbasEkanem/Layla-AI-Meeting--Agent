"""The outbox: everything that leaves the building passes through here, by CODE.

Step 5 is split so no model can send anything:

    dex ∥ vera (LLM, compose-only)  ->  prepare_outbox (code)  ->  approval (interrupt)
                                    ->  deliver (code)         ->  close

* Dex creates Gmail drafts and Vera composes Slack messages. Neither holds a tool
  that sends (see subagent_config/dex/tools.py, subagent_config/vera/tools.py).
* `build_outbox_items` turns their results into the list the operator approves.
  Email previews are RE-READ from Gmail through the transport, never taken from
  the model's report, so the operator approves exactly what would be sent. Any
  item addressed outside the confirmed destinations (`recipients` / `channels`)
  is BLOCKED here and can never be approved or delivered.
* `deliver` sends only the items the operator approved, one by one, recording each
  success in a durable ledger first so a crash-resume can never send twice.

The transport is injected (`Transport` protocol) so the graph runs with fakes in
tests; `GoogleSlackTransport` is the real Gmail + Slack implementation.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Mapping
from typing import Any, Protocol

_log = logging.getLogger("layla.outbox")


class Transport(Protocol):
    """What the code nodes need from the outside world. Every method may raise."""

    def read_email(self, draft_id: str) -> dict:
        """-> {to, cc, bcc: list[str], subject, body} exactly as it would be sent."""

    def send_email(self, draft_id: str) -> str:
        """Send one approved draft -> sent message id."""

    def post_slack(self, item: Mapping[str, Any]) -> str | None:
        """Post one approved Slack item (+ its thread replies) -> permalink/ts."""


class GoogleSlackTransport:
    """Real transport: Gmail drafts API + Slack Web API. Imported lazily so the
    graph module never needs Google/Slack credentials just to compile."""

    def read_email(self, draft_id: str) -> dict:
        from subagent_config.dex import _gmail
        return _gmail.read_draft(draft_id)

    def send_email(self, draft_id: str) -> str:
        from subagent_config.dex import _gmail
        return _gmail.send_approved_draft(draft_id)

    def post_slack(self, item: Mapping[str, Any]) -> str | None:
        from subagent_config.vera import _slack
        if item.get("slack_kind") == "dm":
            channel_id, ts = _slack.send_dm(str(item.get("slack_user_id") or ""),
                                            str(item.get("text") or ""))
            return _slack.permalink(channel_id, ts) or ts
        channel_id, ts = _slack.post_message(str(item.get("target") or ""),
                                             str(item.get("text") or ""),
                                             str(item.get("blocks") or ""))
        for reply in item.get("thread_replies") or []:
            _slack.post_message(str(item.get("target") or ""), str(reply.get("text") or ""),
                                str(reply.get("blocks") or ""), thread_ts=ts)
        return _slack.permalink(channel_id, ts) or ts


# -- pure helpers ----------------------------------------------------------------
def _domain(addr: str | None) -> str:
    return addr.rsplit("@", 1)[-1].lower() if addr and "@" in addr else ""


def _norm(addr: str | None) -> str:
    return (addr or "").strip().lower()


def operator_addresses() -> set[str]:
    """Addresses that may appear in BCC beyond the confirmed recipients: the
    sending account (Dex BCCs the operator by contract, C3)."""
    out = set()
    for var in ("GMAIL_ADDRESS", "LAYLA_OPERATOR_EMAIL"):
        v = _norm(os.getenv(var))
        if v:
            out.add(v)
    return out


def build_outbox_items(state: Mapping[str, Any], transport: Transport) -> list[dict]:
    """Build the approval list from the compose results. Pure apart from the
    transport's read-back of each Gmail draft.

    An item gets `blocked_reason` (and can then never be approved or delivered)
    when: the draft cannot be read back; it is addressed to anyone not in the
    confirmed `recipients` (BCC may also carry the operator's own address); a Slack
    target is not one of the confirmed `channels`; a DM has no Slack user id; the
    text is empty; or the Block Kit JSON does not parse."""
    recips = state.get("recipients") or {}
    allowed = {_norm(a) for a in [*(recips.get("to") or []), *(recips.get("bcc") or [])] if a}
    bcc_allowed = allowed | operator_addresses()
    org_domain = _domain((state.get("meeting_metadata") or {}).get("organiser_email"))

    items: list[dict] = []
    seen: set[str] = set()
    for d in state.get("email_drafts") or []:
        draft_id = str((d or {}).get("draft_id") or "").strip()
        if not draft_id or draft_id in seen:
            continue
        seen.add(draft_id)
        item: dict = {"id": f"email:{draft_id}", "kind": "email", "draft_id": draft_id,
                      "target": str(d.get("to") or ""), "blocked_reason": None}
        try:
            preview = transport.read_email(draft_id)
        except Exception as exc:  # noqa: BLE001 - unreadable draft is never approvable
            item.update(to=[], cc=[], bcc=[], subject=str(d.get("subject") or ""), body="",
                        external=False,
                        blocked_reason=f"could not read the draft back from Gmail: {exc}")
            items.append(item)
            continue
        to = list(preview.get("to") or [])
        cc = list(preview.get("cc") or [])
        bcc = list(preview.get("bcc") or [])
        item.update(to=to, cc=cc, bcc=bcc, subject=str(preview.get("subject") or ""),
                    body=str(preview.get("body") or ""), target=", ".join(to) or item["target"])
        everyone = [*to, *cc, *bcc]
        item["external"] = bool(org_domain) and any(
            _domain(a) and _domain(a) != org_domain for a in everyone)
        stray = [a for a in [*to, *cc] if _norm(a) not in allowed]
        stray += [a for a in bcc if _norm(a) not in bcc_allowed]
        if not to:
            item["blocked_reason"] = "draft has no To address"
        elif stray:
            item["blocked_reason"] = ("addressed to someone who is not a confirmed recipient: "
                                      + ", ".join(stray))
        items.append(item)

    confirmed = {str(c.get("target") or ""): c.get("kind", "channel")
                 for c in state.get("channels") or [] if c.get("target")}
    for n, m in enumerate(state.get("slack_messages") or []):
        target = str((m or {}).get("target") or "").strip()
        kind = confirmed.get(target, m.get("kind") or "channel")
        item = {"id": f"slack:{n}", "kind": "slack", "target": target, "slack_kind": kind,
                "text": str(m.get("text") or ""), "blocks": str(m.get("blocks") or ""),
                "slack_user_id": m.get("slack_user_id"),
                "thread_replies": [dict(r) for r in (m.get("thread_replies") or [])],
                "blocked_reason": None}
        if target not in confirmed:
            item["blocked_reason"] = f"'{target}' is not a confirmed Slack destination"
        elif not item["text"].strip():
            item["blocked_reason"] = "message text is empty"
        elif kind == "dm" and not str(item["slack_user_id"] or "")[:1] in ("U", "W"):
            item["blocked_reason"] = "DM has no resolved Slack user id"
        else:
            for blob in [item["blocks"], *[r.get("blocks") or "" for r in item["thread_replies"]]]:
                if blob:
                    try:
                        json.loads(blob)
                    except (TypeError, ValueError) as exc:
                        item["blocked_reason"] = f"Block Kit JSON does not parse: {exc}"
                        break
        items.append(item)
    return items


def approvable_ids(items: list[Mapping[str, Any]]) -> list[str]:
    return [i["id"] for i in items if not i.get("blocked_reason")]


def normalise_decision(decision: Any, items: list[Mapping[str, Any]]) -> dict:
    """Turn the operator's resume value into {approved, rejected}.

    Only an explicit list of ids under `approved` approves anything; ids that are
    unknown or blocked are ignored. Every other approvable item is rejected — the
    safe default for a malformed or empty answer is to send nothing."""
    ok = approvable_ids(items)
    wanted = decision.get("approved") if isinstance(decision, Mapping) else None
    wanted_set = {str(x) for x in wanted} if isinstance(wanted, (list, tuple, set)) else set()
    approved = [i for i in ok if i in wanted_set]
    rejected = [i for i in ok if i not in wanted_set]
    return {"approved": approved, "rejected": rejected}


def channel_status(results: list[str], *, none_approved: str) -> str:
    """Overall status of one channel from its approved-item results
    ('sent' / 'failed'). `none_approved` is used when nothing was approved."""
    if not results:
        return none_approved
    sent = results.count("sent")
    if sent == len(results):
        return "SENT"
    return "PARTIAL" if sent else "FAILED"
