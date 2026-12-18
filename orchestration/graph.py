"""Assemble the hybrid StateGraph from nodes.py (the topology diagram, in code).

    load_context -> capture -> ivy -> resolve -> milo -> dispatch
                                                             |-- ok  --> dex ∥ vera --> close -> END
                                                             `-- skip -------------> close -> END

`dispatch` is a code router (routing.dispatch_decision wrapped by
nodes.make_dispatch): it fires Dex ∥ Vera automatically when the structural
invariants hold (Milo COMPLETE, at least one destination) and auto-approves
external distribution, so NO operator approval is ever required. When an invariant
fails it routes straight to `close` (HELD/PARTIAL) and nothing is sent. `capture`
may still interrupt() on a live meeting (parking the run until the background poller
resumes it with the transcript); it then routes to "ivy", or to END with FAILED on a
capture timeout/fatal. All agents are injected via `agents`, so this graph compiles
and runs with fakes.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from langgraph.graph import END, START, StateGraph

from . import nodes
from .payloads import (
    build_dex_payload,
    build_ivy_payload,
    build_milo_payload,
    build_vera_payload,
)
from .state import LaylaState


def build_graph(agents: Mapping[str, Any], *, checkpointer=None, store=None,
                partial_go_ahead: bool | None = None):
    """Compile the hybrid graph. `agents` maps 'ivy'/'milo'/'dex'/'vera' (and
    optionally 'layla') to standalone compiled deep-agents exposing `.ainvoke`.

    `partial_go_ahead` pre-answers the dispatch rule at compile time (tests /
    headless callers): True lets a PARTIAL Milo still fan out. Left None, the
    decision reads LAYLA_PARTIAL_DISPATCH. External distribution is always
    auto-approved - there is no human in the loop anymore."""
    g = StateGraph(LaylaState)

    g.add_node("load_context", nodes.load_context)
    g.add_node("capture", nodes.capture, destinations=("ivy", END))
    g.add_node("ivy", nodes.subagent_node(agents, "ivy", build_ivy_payload, nodes.apply_ivy))
    g.add_node("resolve", nodes.resolve)
    g.add_node("milo", nodes.subagent_node(agents, "milo", build_milo_payload, nodes.apply_milo))
    g.add_node("dex", nodes.subagent_node(agents, "dex", build_dex_payload, nodes.apply_dex))
    g.add_node("vera", nodes.subagent_node(agents, "vera", build_vera_payload, nodes.apply_vera))
    g.add_node(
        "dispatch",
        nodes.make_dispatch(partial_go_ahead),
        destinations=("dex", "vera", "close"),
    )
    g.add_node("close", nodes.make_close(agents))

    g.add_edge(START, "load_context")
    g.add_edge("load_context", "capture")
    g.add_edge("ivy", "resolve")
    g.add_edge("resolve", "milo")
    g.add_edge("milo", "dispatch")  # dispatch's Command(goto=...) fans out to dex/vera or falls to close
    g.add_edge("dex", "close")
    g.add_edge("vera", "close")
    g.add_edge("close", END)

    return g.compile(checkpointer=checkpointer, store=store)
