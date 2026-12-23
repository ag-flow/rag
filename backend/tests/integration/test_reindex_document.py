"""Outil MCP `reindex_document` : de la panne d'embedding au document à jour."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import asyncpg
import pytest

from rag.api.mcp_ops_tools import register_ops_tools
from rag.api.mcp_standard import _KeyCtx, _ws_ctx
from rag.api.workspace import _enqueue_push
from rag.db.source_documents import upsert_source_document
from rag.db.workspace_schema import provision_workspace_schema
from rag.extraction.registry import load_registry
from rag.extraction.runner import FileExtraction
from rag.extraction.sandbox import ExtractionLimits
from rag.indexer.noop import NoOpIndexer
from rag.indexer.providers.protocol import EmbeddingAuthError
from rag.schemas.file_ingestion import FileOptions
from rag.services.file_ingestion import accept_file
from rag.sync.executor import execute_next_pending_job
from rag.sync.repo_storage import RepoStorage
from tests.extraction_samples.files import make_docx
from tests.integration._workspace_seed import seed_workspace

OWNER = "owner-1"
PATH = "docs/a.md"


class _Indexer(NoOpIndexer):
    """Service d'embedding débranchable, qui conserve le source comme le vrai."""

    def __init__(self, pool: asyncpg.Pool, ws_pool: asyncpg.Pool) -> None:
        super().__init__(pool)
        self.ws_pool = ws_pool
        self.down = False
        self.indexed: list[dict[str, Any]] = []

    async def index_file(self, **kwargs: Any) -> Any:
        if self.down:
            raise EmbeddingAuthError("service d'embedding en panne")
        self.indexed.append(kwargs)
        await upsert_source_document(
            self.ws_pool,
            **{k: kwargs[k] for k in ("path", "content", "content_hash", "title", "source_url")},
        )
        return await super().index_file(**kwargs)


class _Tool:
    def __init__(self) -> None:
        self.tools: dict[str, Any] = {}

    def tool(self) -> Any:
        return lambda fn: self.tools.setdefault(fn.__name__, fn)


class Bench:
    def __init__(
        self, pool: asyncpg.Pool, ws_pool: asyncpg.Pool, workspace_id: UUID, tmp: Path
    ) -> None:
        self.pool = pool
        self.ws_pool = ws_pool
        self.workspace_id = workspace_id
        self.indexer = _Indexer(pool, ws_pool)
        self._storage = RepoStorage(tmp)
        registry = _Tool()
        register_ops_tools(registry, _ws_ctx)
        self._reindex = registry.tools["reindex_document"]

    async def push(self, content: str, **options: Any) -> UUID:
        values: dict[str, Any] = {
            "title": "Titre",
            "strategy": None,
            "strategy_id": None,
            "force": False,
            "source_url": "https://ex.org/a",
            **options,
        }
        job_id = await _enqueue_push(
            self.pool,
            workspace_id=self.workspace_id,
            triggered_by="push",
            path=PATH,
            content=content,
            correlation_id="corr",
            **values,
        )
        return UUID(job_id)

    async def delete(self) -> None:
        job_id = await self.pool.fetchval(
            "INSERT INTO index_jobs (workspace_id, triggered_by, status, path) "
            "VALUES ($1, 'delete', 'pending', $2) RETURNING id",
            self.workspace_id,
            PATH,
        )
        await self.pool.execute(
            "INSERT INTO delete_job_payloads (job_id, path) VALUES ($1, $2)", job_id, PATH
        )
        await self.run()

    async def run(self, *, down: bool = False) -> None:
        self.indexer.down = down
        assert await execute_next_pending_job(
            config_pool=self.pool,
            storage=self._storage,
            indexer=self.indexer,
            resolver=MagicMock(),
            client_provider=AsyncMock(),
            file_extraction=FileExtraction(
                registry=load_registry(),
                limits=ExtractionLimits(timeout_seconds=30, memory_bytes=1024**3),
            ),
        )

    async def service_restored(self) -> None:
        await self.pool.execute("DELETE FROM indexer_circuit_breakers")

    async def reindex(
        self, path: str = PATH, *, scope: str = "read_write", owner: str = OWNER
    ) -> str:
        registry = MagicMock()
        registry.get_workspace_pool = AsyncMock(return_value=self.ws_pool)
        token = _ws_ctx.set(
            _KeyCtx(
                owner_id=owner,
                scope=scope,
                config_pool=self.pool,
                pool_registry=registry,
                resolver=MagicMock(),
                client_provider=MagicMock(),
            )
        )
        try:
            result: str = await self._reindex(workspace="ws_reindex", path=path)
            return result
        finally:
            _ws_ctx.reset(token)

    async def job_count(self) -> int:
        count: int = await self.pool.fetchval("SELECT count(*) FROM index_jobs")
        return count

    async def kept_contents(self) -> list[str]:
        rows = await self.pool.fetch("SELECT content FROM push_job_payloads")
        return [row["content"] for row in rows]


@pytest.fixture
async def bench(
    migrated: asyncpg.Pool, workspace_test_db: tuple[str, str], tmp_path: Path
) -> AsyncIterator[Bench]:
    _, dsn = workspace_test_db
    await provision_workspace_schema(dsn, dimension=1536)
    async with migrated.acquire() as conn:
        ws_id = await seed_workspace(conn, name="ws_reindex", owner_id=OWNER)
        await conn.execute(
            "INSERT INTO indexer_configs (workspace_id, provider, model, dimension) "
            "VALUES ($1, 'openai', 'text-embedding-3-small', 1536)",
            ws_id,
        )
    ws_pool = await asyncpg.create_pool(dsn, min_size=1, max_size=2)
    try:
        yield Bench(migrated, ws_pool, ws_id, tmp_path)
    finally:
        await ws_pool.close()


async def test_failed_update_is_reindexed_with_its_new_content(bench: Bench) -> None:
    await bench.push("v1")
    await bench.run()
    await bench.push("v2", title="Titre 2")
    await bench.run(down=True)
    assert await bench.kept_contents() == ["v2"]

    answer = json.loads(await bench.reindex())
    assert answer["outcome"] == "queued"
    assert answer["suspended_until"] is not None

    await bench.service_restored()
    await bench.run()
    last = bench.indexer.indexed[-1]
    assert (last["content"], last["title"], last["source_url"]) == (
        "v2",
        "Titre 2",
        "https://ex.org/a",
    )
    job = await bench.pool.fetchrow(
        "SELECT status, triggered_by FROM index_jobs WHERE id = $1", UUID(answer["job_id"])
    )
    assert tuple(job) == ("done", "reindex_document")
    assert await bench.kept_contents() == []


@pytest.mark.parametrize("newer", ["push", "delete"])
async def test_late_retry_does_not_overwrite_newer_request(bench: Bench, newer: str) -> None:
    old_job = await bench.push("v1")
    await bench.pool.execute("UPDATE index_jobs SET retry_after = now() + interval '1 hour'")
    if newer == "push":
        await bench.push("v2")
        await bench.run()
    else:
        await bench.delete()
    await bench.pool.execute("UPDATE index_jobs SET retry_after = NULL")
    await bench.run()
    assert [d["content"] for d in bench.indexer.indexed] == (["v2"] if newer == "push" else [])
    status = await bench.pool.fetchval("SELECT status FROM index_jobs WHERE id = $1", old_job)
    assert status == "skipped"
    assert await bench.kept_contents() == []


async def test_only_latest_failed_version_is_kept(bench: Bench) -> None:
    for content in ("v1", "v2"):
        await bench.push(content)
        await bench.run(down=True)
        await bench.service_restored()
    assert await bench.kept_contents() == ["v2"]


async def test_indexed_document_is_reindexed_even_if_unchanged(bench: Bench) -> None:
    await bench.push("v1")
    await bench.run()
    await bench.reindex()
    await bench.run()
    assert [d["content"] for d in bench.indexer.indexed] == ["v1", "v1"]


async def test_original_strategy_is_reapplied(bench: Bench) -> None:
    strategy = await bench.pool.fetchrow(
        "SELECT id, slug FROM chunking_strategies "
        "WHERE owner_id IS NULL AND workspace_id IS NULL ORDER BY slug LIMIT 1"
    )
    await bench.push("v1", strategy=strategy["slug"], strategy_id=strategy["id"])
    await bench.run()
    for _ in range(2):
        await bench.reindex()
        await bench.run()
    assert [d["strategy_id"] for d in bench.indexer.indexed] == [strategy["id"]] * 3


async def test_vanished_strategy_is_refused_not_replaced(bench: Bench) -> None:
    await bench.push("v1", strategy="disparue")
    await bench.run()
    assert "disparue" in await bench.reindex()
    assert await bench.job_count() == 1


async def test_waiting_job_is_restarted_not_duplicated(bench: Bench) -> None:
    job_id = await bench.push("v1")
    await bench.pool.execute(
        "UPDATE index_jobs SET retry_after = now() + interval '4 hours', retry_count = 8"
    )
    answer = json.loads(await bench.reindex())
    assert (answer["job_id"], answer["outcome"]) == (str(job_id), "restarted")
    assert await bench.job_count() == 1
    await bench.run()
    assert bench.indexer.indexed[0]["content"] == "v1"


async def test_running_job_is_left_alone(bench: Bench) -> None:
    await bench.push("v1")
    await bench.pool.execute("UPDATE index_jobs SET status = 'running'")
    assert json.loads(await bench.reindex())["outcome"] == "already_running"
    assert await bench.job_count() == 1


async def test_lost_content_is_reported_instead_of_reindexing_old_version(bench: Bench) -> None:
    await bench.push("v1")
    await bench.run()
    await bench.push("v2")
    await bench.run(down=True)
    await bench.pool.execute("DELETE FROM push_job_payloads")
    answer = await bench.reindex()
    assert "poussé de nouveau" in answer
    assert "en panne" in answer
    assert await bench.job_count() == 2


async def test_deleted_document_is_not_resurrected(bench: Bench) -> None:
    await bench.push("v1")
    await bench.run(down=True)
    await bench.service_restored()
    await bench.delete()
    assert await bench.kept_contents() == []
    assert "Aucun contenu conservé" in await bench.reindex()


async def test_failed_file_keeps_extracted_text_not_the_file(bench: Bench) -> None:
    await accept_file(
        bench.pool,
        load_registry(),
        workspace="ws_reindex",
        workspace_id=bench.workspace_id,
        owner_id=OWNER,
        file_name="Note.docx",
        declared_mime=None,
        content=make_docx(lambda d: d.add_paragraph("Bonjour")),
        options=FileOptions(),
    )
    await bench.run(down=True)
    assert await bench.pool.fetchval("SELECT count(*) FROM file_job_payloads") == 0
    await bench.service_restored()
    await bench.reindex("Note.docx")
    await bench.run()
    assert bench.indexer.indexed[0]["content"] == "Bonjour\n"


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"scope": "read"}, "Accès refusé"),
        ({"owner": "someone-else"}, "introuvable"),
        ({"path": "../secret"}, "Chemin invalide"),
        ({"path": "docs/inconnu.md"}, "Aucun contenu conservé"),
    ],
)
async def test_refusals_queue_nothing(bench: Bench, kwargs: dict[str, str], expected: str) -> None:
    await bench.push("v1")
    await bench.run()
    assert expected in await bench.reindex(**kwargs)
    assert await bench.job_count() == 1
