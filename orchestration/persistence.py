"""Checkpointer + store factories for Layla's graph (the Write context lever).

Layla checkpoints after every hop (LAYLA.md C8) and keeps operator memory in a
store with a semantic index. Production is Postgres (AsyncPostgresSaver +
AsyncPostgresStore, per memory_config.py); with no POSTGRES_CONN_STRING set we
fall back to in-memory equivalents so the graph still runs in dev and tests.

Both factories are async context managers so a FastAPI lifespan (or a plain
`async with`) owns the connection pool for the process lifetime:

    async with open_checkpointer() as saver, open_store() as store:
        graph = build_graph(agents, checkpointer=saver, store=store)
        ...
"""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

_log = logging.getLogger("layla.persistence")

# 384 = all-MiniLM-L6-v2 dims (memory_config.embedding_model).
_EMBED_DIMS = 384


def _conn_string() -> str:
    return os.getenv("POSTGRES_CONN_STRING", "").strip()


def _store_index() -> dict:
    """Semantic-search index config for the store (lazy embedding proxy)."""
    from memory_config import embedding_model
    return {"dims": _EMBED_DIMS, "embed": embedding_model}


@asynccontextmanager
async def open_checkpointer() -> AsyncIterator[object]:
    """Yield a checkpointer: AsyncPostgresSaver when configured, else InMemorySaver."""
    conn = _conn_string()
    if conn:
        from psycopg import AsyncConnection
        from psycopg.rows import dict_row
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

        # prepare_threshold=None disables server-side named prepared statements,
        # which is required when connecting through connection poolers like Supavisor / PgBouncer.
        async with await AsyncConnection.connect(
            conn, autocommit=True, prepare_threshold=None, row_factory=dict_row
        ) as connection:
            saver = AsyncPostgresSaver(conn=connection)
            await saver.setup()
            _log.info("checkpointer: AsyncPostgresSaver (Postgres)")
            yield saver
    else:
        from langgraph.checkpoint.memory import InMemorySaver
        _log.warning(
            "POSTGRES_CONN_STRING not set - using InMemorySaver "
            "(checkpoints are process-local and lost on exit)"
        )
        yield InMemorySaver()


@asynccontextmanager
async def open_store() -> AsyncIterator[object]:
    """Yield a memory store with a semantic index.

    AsyncPostgresStore when configured, else InMemoryStore. memory_manager.py's
    tools resolve this via get_store(), so Layla's graph must be compiled WITH it
    (and the index makes search_memory/search_experience semantic).
    """
    conn = _conn_string()
    if conn:
        from psycopg import AsyncConnection
        from psycopg.rows import dict_row
        from langgraph.store.postgres.aio import AsyncPostgresStore

        async with await AsyncConnection.connect(
            conn, autocommit=True, prepare_threshold=None, row_factory=dict_row
        ) as connection:
            store = AsyncPostgresStore(conn=connection, index=_store_index())
            await store.setup()
            _log.info("store: AsyncPostgresStore (Postgres, semantic index)")
            yield store
    else:
        from langgraph.store.memory import InMemoryStore
        _log.warning("POSTGRES_CONN_STRING not set - using InMemoryStore")
        try:
            store = InMemoryStore(index=_store_index())
        except Exception:  # embeddings/deps unavailable in a bare env
            _log.warning("store index unavailable - InMemoryStore without semantic index")
            store = InMemoryStore()
        yield store
