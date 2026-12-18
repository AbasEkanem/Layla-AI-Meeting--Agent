"""Layla's deterministic orchestration harness.

Hybrid architecture: a code skeleton owns the flow (sequence, payload projection,
gates, resume, status mapping) while isolated deep-agent nodes (Ivy/Milo/Dex/Vera
+ a scoped Layla node) do the reasoning. The skeleton *hands* context; the agents
*think* within it. See LAYLA.md and skills/layla/ for the contract this implements.
"""
