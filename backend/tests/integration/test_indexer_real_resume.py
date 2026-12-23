"""Reprise de la vectorisation : une panne en cours de document ne fait pas
recalculer les chunks déjà vectorisés (push global du 2026-12-23, où des gros
documents repartaient de zéro à chaque timeout)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import asyncpg
import pytest
import pytest_asyncio

from rag.db.pool import WorkspacePoolRegistry
from rag.db.workspace_schema import drop_workspace_database
from rag.indexer.providers.protocol import BatchCallback, EmbeddingProviderUnreachable
from rag.indexer.real import RealIndexer
from rag.schemas.admin import IndexerCreateSpec, WorkspaceCreateResolved
from rag.schemas.harpocrate_vaults import VaultSummary
from rag.services.endpoint_failover import FailoverSpec, ServiceSpec
from rag.services.workspaces import create_workspace

_DIM = 1024  # mxbai-embed-large
_SECTIONS = 4
_CONTENT = "\n\n".join(f"# Titre {i}\n\nCorps de la section {i}." for i in range(_SECTIONS))


class _FlakyProvider:
    """Un texte par lot, comme Ollama ; tombe en panne au texte n° `fail_at`."""

    def __init__(self, *, fail_at: int | None = None) -> None:
        self.fail_at = fail_at
        self.embedded: list[str] = []

    async def embed_texts(
        self, texts: list[str], *, on_batch: BatchCallback | None = None
    ) -> list[list[float]]:
        vectors: list[list[float]] = []
        for index, text in enumerate(texts):
            if index == self.fail_at:
                raise EmbeddingProviderUnreachable("ReadTimeout")
            # Première composante propre au texte : une inversion se verrait.
            vector = [float(len(self.embedded) + 1)] + [0.0] * (_DIM - 1)
            self.embedded.append(text)
            if on_batch is not None:
                await on_batch([text], [vector])
            vectors.append(vector)
        return vectors


@dataclass
class _Ctx:
    config_pool: asyncpg.Pool
    ws_pool: asyncpg.Pool
    indexer: RealIndexer
    workspace_id: UUID
    providers: dict[str, _FlakyProvider]

    async def index(self, content: str = _CONTENT) -> None:
        await self.indexer.index_file(
            workspace_id=self.workspace_id,
            path="t.md",
            content=content,
            content_hash="sha256:x",
            indexer_used="ollama/mxbai-embed-large",
        )

    async def count(self, table: str) -> int:
        queries = {
            "embeddings": "SELECT count(*) FROM embeddings",
            "partial_vectors": "SELECT count(*) FROM partial_vectors",
        }
        return await self.ws_pool.fetchval(queries[table])


@pytest_asyncio.fixture(params=["structured", "legacy"])
async def ctx(
    request: pytest.FixtureRequest, migrated: asyncpg.Pool, admin_dsn: str, pg_container: str
) -> AsyncIterator[_Ctx]:
    vaults = MagicMock()
    vaults.get_default = AsyncMock(
        return_value=MagicMock(spec=VaultSummary, id=uuid4(), **{"name": "rag"})
    )
    ws = await create_workspace(
        request=WorkspaceCreateResolved(
            name="ws_resume",
            label="ws_resume",
            indexer=IndexerCreateSpec(
                provider="ollama",
                model="mxbai-embed-large",
                api_key_ref=None,
                base_url="http://stub:11434",
            ),
        ),
        config_pool=migrated,
        admin_dsn=admin_dsn,
        resolver=MagicMock(),
        harpocrate_vaults_service=vaults,
    )
    await migrated.execute(
        "UPDATE chunking_configs SET engine=$2, strategy='paragraph', "
        "max_chars=40, min_chars=1, overlap_chars=0 WHERE workspace_id=$1",
        ws["id"],
        request.param,
    )
    row = await migrated.fetchrow("SELECT * FROM workspaces WHERE id=$1", ws["id"])
    registry = WorkspacePoolRegistry(config_dsn=pg_container, admin_dsn=admin_dsn)
    await registry.start()
    providers = {"http://stub:11434": _FlakyProvider(), "http://fallback": _FlakyProvider()}
    try:
        yield _Ctx(
            config_pool=migrated,
            ws_pool=await registry.get_workspace_pool(row["name"], row["rag_cnx"]),
            indexer=RealIndexer(
                config_pool=migrated,
                pool_registry=registry,
                secret_resolver=MagicMock(),
                client_provider=MagicMock(),
                provider_factory=lambda **kw: providers[kw["base_url"]],
            ),
            workspace_id=ws["id"],
            providers=providers,
        )
    finally:
        await registry.close_all()
        await drop_workspace_database(admin_dsn, row["rag_base"])
        await migrated.execute("DELETE FROM workspaces WHERE id=$1", ws["id"])


async def test_retry_embeds_only_missing_chunks(ctx: _Ctx) -> None:
    provider = ctx.providers["http://stub:11434"]
    provider.fail_at = 2
    with pytest.raises(EmbeddingProviderUnreachable):
        await ctx.index()
    # Rien de cherchable tant que le document n'est pas complet.
    assert await ctx.count("embeddings") == 0
    assert await ctx.count("partial_vectors") == 2

    provider.fail_at = None
    await ctx.index()

    total = await ctx.count("embeddings")
    assert total > 2
    assert len(provider.embedded) == len(set(provider.embedded)) == total
    rows = await ctx.ws_pool.fetch("SELECT content, embedding::text AS v FROM embeddings")
    first = {r["content"]: float(r["v"][1:].split(",")[0]) for r in rows}
    assert first == {text: i + 1.0 for i, text in enumerate(provider.embedded)}
    assert await ctx.count("partial_vectors") == 0


async def test_new_content_replaces_leftover_vectors(ctx: _Ctx) -> None:
    provider = ctx.providers["http://stub:11434"]
    provider.fail_at = 2
    with pytest.raises(EmbeddingProviderUnreachable):
        await ctx.index()
    provider.fail_at = None
    await ctx.index("# Autre\n\nTout a changé.")
    assert await ctx.count("partial_vectors") == 0


async def test_delete_purges_leftover_vectors(ctx: _Ctx) -> None:
    ctx.providers["http://stub:11434"].fail_at = 2
    with pytest.raises(EmbeddingProviderUnreachable):
        await ctx.index()
    await ctx.indexer.delete_file(workspace_id=ctx.workspace_id, path="t.md")
    assert await ctx.count("partial_vectors") == 0


async def test_fallback_embeds_only_what_primary_left(
    ctx: _Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = FailoverSpec(
        endpoint_id=str(uuid4()),
        failure_threshold=1,
        cooldown_seconds=60,
        fallback=ServiceSpec(
            provider="ollama",
            model="mxbai-embed-large",
            api_key_ref=None,
            base_url="http://fallback",
        ),
    )
    monkeypatch.setattr("rag.indexer.real.load_failover", AsyncMock(return_value=spec))
    primary, fallback = ctx.providers["http://stub:11434"], ctx.providers["http://fallback"]
    primary.fail_at = 2
    await ctx.index()
    assert len(primary.embedded) == 2
    assert fallback.embedded
    assert not set(primary.embedded) & set(fallback.embedded)
    assert await ctx.count("embeddings") == 2 + len(fallback.embedded)
