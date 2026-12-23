"""Table workspace `partial_vectors` (migration ws 007) : accès, dimension copiée
de `embeddings`, base existante et changement d'indexeur."""

from __future__ import annotations

from collections.abc import AsyncIterator

import asyncpg
import pytest
import pytest_asyncio

from rag.db.partial_vectors import (
    db_delete_partial_vectors,
    db_load_partial_vectors,
    db_save_partial_vectors,
)
from rag.db.workspace_migrations import apply_pending
from rag.db.workspace_schema import provision_workspace_schema, reset_workspace_schema


@pytest_asyncio.fixture
async def ws_pool(workspace_test_db: tuple[str, str]) -> AsyncIterator[asyncpg.Pool]:
    _, dsn = workspace_test_db
    await provision_workspace_schema(dsn, dimension=2)
    pool = await asyncpg.create_pool(dsn, min_size=1, max_size=2)
    try:
        yield pool
    finally:
        await pool.close()


async def test_load_without_rows_returns_empty(ws_pool: asyncpg.Pool) -> None:
    assert await db_load_partial_vectors(ws_pool, path="a.md", indexer="p/m") == {}


async def test_save_then_load_is_scoped_by_path_and_indexer(ws_pool: asyncpg.Pool) -> None:
    await db_save_partial_vectors(ws_pool, path="a.md", indexer="p/m", vectors={"h1": [1.0, 2.0]})
    await db_save_partial_vectors(ws_pool, path="a.md", indexer="p/autre", vectors={"h1": [9, 9]})
    await db_save_partial_vectors(ws_pool, path="b.md", indexer="p/m", vectors={"h1": [8, 8]})
    loaded = await db_load_partial_vectors(ws_pool, path="a.md", indexer="p/m")
    assert loaded == {"h1": [1.0, 2.0]}


async def test_save_twice_keeps_one_row(ws_pool: asyncpg.Pool) -> None:
    for _ in range(2):
        await db_save_partial_vectors(ws_pool, path="a.md", indexer="p/m", vectors={"h": [1, 2]})
    assert await ws_pool.fetchval("SELECT count(*) FROM partial_vectors") == 1


async def test_delete_removes_only_the_path(ws_pool: asyncpg.Pool) -> None:
    for path in ("a.md", "b.md"):
        await db_save_partial_vectors(ws_pool, path=path, indexer="p/m", vectors={"h": [1, 2]})
    await db_delete_partial_vectors(ws_pool, "a.md")
    assert await ws_pool.fetch("SELECT path FROM partial_vectors") == [("b.md",)]


async def test_vector_of_wrong_dimension_is_rejected(ws_pool: asyncpg.Pool) -> None:
    """Sinon un vecteur inutilisable serait repris à chaque nouvel essai."""
    with pytest.raises(asyncpg.DataError):
        await db_save_partial_vectors(ws_pool, path="a.md", indexer="p/m", vectors={"h": [1, 2, 3]})


async def test_migration_applies_on_existing_base(workspace_test_db: tuple[str, str]) -> None:
    """Base déjà en version 006, avec des données : seule la 007 est rejouée."""
    _, dsn = workspace_test_db
    await provision_workspace_schema(dsn, dimension=2)
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute("DROP TABLE partial_vectors")
        await conn.execute("DELETE FROM workspace_schema_migrations WHERE version >= 7")
        await conn.execute(
            "INSERT INTO embeddings (path, chunk_index, content, embedding) "
            "VALUES ('a.md', 0, 'x', '[1,2]')"
        )
        assert await apply_pending(dsn) >= 1
        assert await conn.fetchval("SELECT count(*) FROM embeddings") == 1
        assert await conn.fetchval("SELECT count(*) FROM partial_vectors") == 0
    finally:
        await conn.close()


async def test_indexer_change_drops_vectors_and_follows_dimension(
    workspace_test_db: tuple[str, str],
) -> None:
    _, dsn = workspace_test_db
    await provision_workspace_schema(dsn, dimension=2)
    pool = await asyncpg.create_pool(dsn, min_size=1, max_size=1)
    await db_save_partial_vectors(pool, path="a.md", indexer="p/m", vectors={"h": [1, 2]})
    await pool.close()

    await reset_workspace_schema(dsn)
    await provision_workspace_schema(dsn, dimension=3)

    pool = await asyncpg.create_pool(dsn, min_size=1, max_size=1)
    try:
        assert await db_load_partial_vectors(pool, path="a.md", indexer="p/m") == {}
        await db_save_partial_vectors(pool, path="a.md", indexer="p/m", vectors={"h": [1, 2, 3]})
    finally:
        await pool.close()
