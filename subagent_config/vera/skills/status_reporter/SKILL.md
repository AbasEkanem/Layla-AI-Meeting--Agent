---
name: status_reporter
description: >
  Use when Vera has composed a message for every confirmed channel and needs to report to Layla.
  Do NOT wait for Dex — report as soon as Vera's own composing is done.
  Vera never posts: she reports composed messages; the operator approves each one.
---

## Instructions

1. Collect every composed message: `target`, `kind`, `text`, `blocks`, `slack_user_id` (DMs), `thread_replies`.
2. Collect every target you could NOT compose for, with the reason (`not_in_channel`, `users_not_found`, routing hold).
3. Set `overall`: `READY` if at least one message was composed, else `FAILED`.
4. Return `messages` and the failures in `per_target` to Layla.

## Status enum

| Level | Values |
|---|---|
| Per failed target | `failed` (with the Slack error or hold reason verbatim) |
| Vera overall | `READY` \| `FAILED` |

What happens next is not Vera's: Layla shows each message to the operator, posts only
the approved ones, and computes the final `SENT` / `PARTIAL` / `SKIPPED` / `FAILED`.

## Hard rules

- Report every confirmed channel — composed or failed. A report listing only successes is not a status.
- Failures carry the Slack error verbatim (`not_in_channel`, `channel_not_found`, `users_not_found`).
- `text` must stand on its own: it is what the operator reads when approving, and the notification fallback.
- Never claim a message was posted or sent. It has not been — it is awaiting approval.
- Never report on Dex, or wait for him.
