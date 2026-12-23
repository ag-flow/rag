"""Migrations 102 et 103 : payload de fichier et catalogue d'extraction livré."""

from __future__ import annotations

import shutil
from pathlib import Path
from uuid import UUID

import asyncpg
import pytest

from rag.db.migrations import run_migrations
from rag.extraction.registry import load_registry
from rag.services.extraction_routing import load_extraction
from tests.integration._workspace_seed import seed_workspace

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"


async def _job(conn: asyncpg.Connection, ws: UUID, triggered_by: str) -> UUID:
    job: UUID = await conn.fetchval(
        "INSERT INTO index_jobs (workspace_id, triggered_by, status) "
        "VALUES ($1, $2, 'pending') RETURNING id",
        ws,
        triggered_by,
    )
    return job


async def test_file_payload_disappears_with_its_job(session_pool: asyncpg.Pool) -> None:
    await run_migrations(session_pool, MIGRATIONS_DIR)
    async with session_pool.acquire() as conn:
        ws = await seed_workspace(conn, name="ws_m102")
        job = await _job(conn, ws, "file")
        await conn.execute(
            "INSERT INTO file_job_payloads "
            "(job_id, path, file_name, extension, content, extraction_strategy_id) "
            "VALUES ($1, 'a.pdf', 'a.pdf', '.pdf', $2, gen_random_uuid())",
            job,
            b"%PDF",
        )
        await conn.execute("DELETE FROM index_jobs WHERE id = $1", job)
        assert await conn.fetchval("SELECT count(*) FROM file_job_payloads") == 0


@pytest.mark.parametrize(
    "triggered_by",
    [
        "webhook",
        "manual",
        "push",
        "schedule",
        "reindex_indexer_change",
        "reindex_chunking_change",
        "reindex_document",
        "delete",
        "rebuild_lexical_index",
    ],
)
async def test_previous_job_triggers_stay_valid(
    session_pool: asyncpg.Pool, triggered_by: str
) -> None:
    await run_migrations(session_pool, MIGRATIONS_DIR)
    async with session_pool.acquire() as conn:
        ws = await seed_workspace(conn, name="ws_m102")
        await _job(conn, ws, triggered_by)
        with pytest.raises(asyncpg.CheckViolationError):
            await _job(conn, ws, "inconnu")


async def test_default_bindings_are_usable_by_the_shipped_extractors(
    session_pool: asyncpg.Pool,
) -> None:
    await run_migrations(session_pool, MIGRATIONS_DIR)
    registry = load_registry()
    async with session_pool.acquire() as conn:
        rows = await conn.fetch("SELECT extension, strategy_id FROM extraction_extension_bindings")
        for row in rows:
            await load_extraction(
                conn, registry, strategy_id=row["strategy_id"], extension=row["extension"]
            )
    supported = {e for m in registry.manifests() for e in m.extensions}
    assert {row["extension"] for row in rows} == supported


async def test_defaults_do_not_override_an_existing_catalog(
    session_pool: asyncpg.Pool, tmp_path: Path
) -> None:
    for source in MIGRATIONS_DIR.glob("*.sql"):
        if source.name < "103":
            shutil.copy(source, tmp_path)
    await run_migrations(session_pool, tmp_path)
    own = await session_pool.fetchval(
        "INSERT INTO extraction_strategies (label, slug, extractor_slug) "
        "VALUES ('Mon Word', 'extract.docx', 'autre') RETURNING id"
    )
    await session_pool.execute(
        "INSERT INTO extraction_extension_bindings (extension, strategy_id) VALUES ('.pdf', $1)",
        own,
    )

    await run_migrations(session_pool, MIGRATIONS_DIR)

    bindings = dict(
        await session_pool.fetch(
            "SELECT b.extension, s.extractor_slug FROM extraction_extension_bindings b "
            "JOIN extraction_strategies s ON s.id = b.strategy_id"
        )
    )
    assert bindings[".pdf"] == "autre"
    assert ".docx" not in bindings
    assert bindings[".pptx"] == "pptx"
