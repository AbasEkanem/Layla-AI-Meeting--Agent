---
name: thread_manager
description: >
  Use when Vera's ticket list exceeds five rows or carries a full action item table.
  Do NOT use for short messages — those are a single composed message via block_kit_composer.
  Do NOT put in a thread anything barred from the channel itself.
---

## Instructions

1. Compose the summary variant from `block_kit_composer` as the channel message — five rows maximum, highest priority first.
2. Include `:thread: Full details in thread` at the bottom of the channel message.
3. Compose the full list as ONE entry in that message's `thread_replies`: every ticket, every assignee, every unassigned item.
4. Hand the message (with its thread reply) to `status_reporter`. If the operator approves it, Layla's code posts the channel message and then the reply in its thread.

## Split

| Channel message | Thread reply |
|---|---|
| Ticket count, report link, board link | Every ticket with key, summary, assignee, priority |
| Executive summary, 2–3 sentences | Full unassigned list with reasons |
| Critical and High items only | Medium and Low items |
| Unassigned count | Open questions and blockers from the report |

## Hard rules

- The channel message must stand alone. Someone who never opens the thread should still know a meeting was processed, how many tickets exist, and where the report is.
- The thread is supplementary, never load-bearing. Nothing actionable appears only in the thread.
- Sensitivity rules apply identically in a thread. A thread in a public channel is public, so the same gate holds: no compensation, credentials, unreleased financials, or personnel matters, and no link to a doc containing them.
- One thread reply per channel message.
