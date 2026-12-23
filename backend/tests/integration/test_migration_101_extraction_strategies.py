"""Migration 101 : domaine d'extraction ajouté sans toucher au chunking."""

from __future__ import annotations

import shutil
from pathlib import Path

import asyncpg
import pytest

from rag.db.migrations import run_migrations
from tests.integration._workspace_seed import seed_workspace

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"

_CHUNKING_TABLES = (
    "chunking_strategies",
    "chunking_extension_categories",
    "chunking_category_strategies",
)
_INSERT_STRATEGY = (
    "INSERT INTO extraction_strategies (workspace_id, label, slug, extractor_slug) "
    "VALUES ($1, 'S', 'extract.s', 'slides') RETURNING id"
)
_INSERT_BINDING = (
    "INSERT INTO extraction_extension_bindings (workspace_id, extension, strategy_id) "
    "VALUES ($1, $2, $3)"
)
_COUNT_OWNED = "SELECT count(*) FROM {} WHERE workspace_id IS NOT NULL"


async def _chunking_snapshot(pool: asyncpg.Pool) -> dict[str, list[tuple[object, ...]]]:
    return {
        table: [tuple(r) for r in await pool.fetch(f"SELECT * FROM {table} ORDER BY id")]  # noqa: S608
        for table in _CHUNKING_TABLES
    }


async def test_migration_on_existing_database_preserves_workspaces_and_chunking(
    session_pool: asyncpg.Pool, tmp_path: Path
) -> None:
    for source in MIGRATIONS_DIR.glob("*.sql"):
        if source.name < "101":
            shutil.copy(source, tmp_path)
    await run_migrations(session_pool, tmp_path)
    async with session_pool.acquire() as conn:
        ws = await seed_workspace(conn, name="ws_m101")
    before = await _chunking_snapshot(session_pool)
    assert before["chunking_strategies"]

    await run_migrations(session_pool, MIGRATIONS_DIR)

    assert await _chunking_snapshot(session_pool) == before
    assert await session_pool.fetchval("SELECT name FROM workspaces WHERE id = $1", ws) == "ws_m101"


async def test_workspace_deletion_cascades_despite_bound_strategy(
    session_pool: asyncpg.Pool,
) -> None:
    await run_migrations(session_pool, MIGRATIONS_DIR)
    async with session_pool.acquire() as conn:
        ws = await seed_workspace(conn, name="ws_m101")
        strategy = await conn.fetchval(_INSERT_STRATEGY, ws)
        await conn.execute(_INSERT_BINDING, ws, ".pptx", strategy)
        with pytest.raises(asyncpg.ForeignKeyViolationError):
            await conn.execute("DELETE FROM extraction_strategies WHERE id = $1", strategy)
        await conn.execute("DELETE FROM workspaces WHERE id = $1", ws)
        assert await conn.fetchval(_COUNT_OWNED.format("extraction_strategies")) == 0
        assert await conn.fetchval(_COUNT_OWNED.format("extraction_extension_bindings")) == 0


async def test_uniqueness_is_per_scope(session_pool: asyncpg.Pool) -> None:
    await run_migrations(session_pool, MIGRATIONS_DIR)
    async with session_pool.acquire() as conn:
        ws = await seed_workspace(conn, name="ws_m101")
        shared = await conn.fetchval(_INSERT_STRATEGY, None)
        await conn.execute(_INSERT_STRATEGY, ws)
        await conn.execute(_INSERT_BINDING, None, ".odp", shared)
        await conn.execute(_INSERT_BINDING, ws, ".odp", shared)
        for scope in (None, ws):
            with pytest.raises(asyncpg.UniqueViolationError):
                await conn.execute(_INSERT_STRATEGY, scope)
            with pytest.raises(asyncpg.UniqueViolationError):
                await conn.execute(_INSERT_BINDING, scope, ".odp", shared)


@pytest.mark.parametrize("extension", ["pptx", ".PPTX", "../x", "."])
async def test_non_canonical_extension_is_refused(
    session_pool: asyncpg.Pool, extension: str
) -> None:
    await run_migrations(session_pool, MIGRATIONS_DIR)
    async with session_pool.acquire() as conn:
        strategy = await conn.fetchval(_INSERT_STRATEGY, None)
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(_INSERT_BINDING, None, extension, strategy)
