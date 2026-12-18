"""Vera's tools — Slack READ-ONLY lookups. Vera is COMPOSE-ONLY.

Exposed as VERA_TOOLS and referenced by agent.py's spec:
  - lookup_slack_user_by_email  : email → Slack user ID (for @mentions and DMs)
  - check_channel_membership    : is the bot in this channel? (C11 — never joins uninvited)

Vera holds NO tool that posts. She returns the composed messages in her
structured result (contracts.VeraResult.messages); the graph shows every message
to the operator, pauses for per-message approval, and code posts only the
approved ones (_slack.post_message / _slack.send_dm, via orchestration/outbox.py).

Not tools — pure skill/prompt logic:
  - Channel routing decision                  → channel_routing skill + agent reasoning
  - Block Kit composition                     → block_kit_composer skill
"""

from __future__ import annotations

from langchain_core.tools import BaseTool
from langchain.tools import tool

from . import _slack


@tool
def lookup_slack_user_by_email(email: str) -> str:
    """Resolve an email address to a Slack user ID and display name.

    Use to fill `slack_user_id` for a DM and before any actionable @mention in Block Kit.
    Only call with an email from owner_resolved — never from a spoken name.

    Args:
        email: Confirmed email address (from Layla's owner_resolved or recipients).

    Returns:
        'user_id=U0123ABC  display_name=Jane Smith  email=jane@example.com'
        'NOT_FOUND: no Slack user matches <email>'
        or 'ERROR: ...'
    """
    if not email or "@" not in email:
        return f"ERROR: '{email}' is not a valid email address."

    try:
        client = _slack.slack_client()
        resp = client.users_lookupByEmail(email=email)
        user = resp["user"]
        return (
            f"user_id={user['id']}  "
            f"display_name={user.get('real_name', user.get('name', '?'))}  "
            f"email={user.get('profile', {}).get('email', email)}"
        )

    except _slack.SlackAuthError as e:
        return f"ERROR: Slack auth not configured — {e}"
    except Exception as e:  # noqa: BLE001
        err = str(e)
        if "users_not_found" in err or "user_not_found" in err:
            return f"NOT_FOUND: no Slack user matches '{email}'. Do not @mention or DM — report unresolved."
        return f"ERROR: user lookup failed — {err}"


@tool
def check_channel_membership(channel: str) -> str:
    """Check whether the bot is a member of a Slack channel.

    Vera must call this for every channel she composes for. A channel the bot is not in
    is a failure to report to Layla — never an invitation to join uninvited (C11).

    Args:
        channel: Channel name (e.g. '#eng') or Slack channel ID ('C0123ABC').

    Returns:
        'MEMBER  channel=C0123ABC  name=#eng'
        'NOT_MEMBER  channel=C0123ABC  name=#eng  → Report failure to Layla. Do not join.'
        or 'ERROR: ...'
    """
    if not channel:
        return "ERROR: channel is required."

    try:
        client = _slack.slack_client()
        channel_id = _slack.resolve_channel(client, channel)
        is_member = _slack.is_bot_in_channel(client, channel_id)

        # Get channel name for the report.
        try:
            info = client.conversations_info(channel=channel_id)
            name = "#" + info["channel"].get("name", channel_id)
        except Exception:  # noqa: BLE001
            name = channel_id

        if is_member:
            return f"MEMBER  channel={channel_id}  name={name}"
        return (
            f"NOT_MEMBER  channel={channel_id}  name={name}\n"
            "Report this as a failure to Layla. Do not attempt to join the channel."
        )

    except _slack.SlackAuthError as e:
        return f"ERROR: Slack auth not configured — {e}"
    except Exception as e:  # noqa: BLE001
        return f"ERROR: membership check failed — {e}"


# Grouped export referenced by agent.py's spec.
VERA_TOOLS: list[BaseTool] = [
    lookup_slack_user_by_email,
    check_channel_membership,
]
