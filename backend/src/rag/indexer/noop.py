from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

import asyncpg
import structlog

from rag.db.indexed_documents import update_document_metadata
from rag.indexer.protocol import IndexOutcome, StoredSourceDocument

log = structlog.get_logger(__name__)


class NoOpIndexer:
    """Implémentation M3 de `IndexerProtocol` : maintient seulement
    `indexed_documents` (hash + indexer_used), NE touche PAS à pgvector.

    Remplacé en M4 par un indexer qui ajoute chunking + embeddings +
    upsert pgvector.
    """

    def __init__(self, config_pool: asyncpg.Pool) -> None:
        self._config_pool = config_pool

    async def index_file(
        self,
        *,
        workspace_id: UUID,
        path: str,
        content: str,
        content_hash: str,
        indexer_used: str,
        title: str | None = None,
        strategy_id: UUID | None = None,
        extra_metadata: Mapping[str, Any] | None = None,
        source_url: str | None = None,
        store_source: bool = False,
    ) -> IndexOutcome:
        """INSERT/UPDATE `indexed_documents` via ON CONFLICT. Retourne un
        résultat fictif (1 chunk, pas de stratégie). `content`, `strategy_id`,
        `extra_metadata` et `store_source` ignorés en M3.
        """
        async with self._config_pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO indexed_documents
                    (workspace_id, path, content_hash, indexer_used, title,
                     source_url, indexed_at)
                VALUES ($1, $2, $3, $4, $5, $6, now())
                ON CONFLICT (workspace_id, path) DO UPDATE
                SET content_hash = EXCLUDED.content_hash,
                    indexer_used = EXCLUDED.indexer_used,
                    title        = EXCLUDED.title,
                    source_url   = COALESCE(EXCLUDED.source_url,
                                            indexed_documents.source_url),
                    indexed_at   = EXCLUDED.indexed_at
                """,
                workspace_id,
                path,
                content_hash,
                indexer_used,
                title,
                source_url,
            )
        log.info(
            "noop_indexer.index_file",
            workspace_id=str(workspace_id),
            path=path,
            content_len=len(content),
        )
        return IndexOutcome(chunks=1, strategy=None)

    async def refresh_metadata(
        self, *, workspace_id: UUID, path: str, title: str | None, source_url: str | None
    ) -> None:
        await update_document_metadata(
            self._config_pool,
            workspace_id=workspace_id,
            path=path,
            title=title,
            source_url=source_url,
        )

    async def delete_file(self, *, workspace_id: UUID, path: str) -> None:
        """DELETE indexed_documents. Idempotent (silencieux si absent)."""
        async with self._config_pool.acquire() as conn:
            await conn.execute(
                "DELETE FROM indexed_documents WHERE workspace_id=$1 AND path=$2",
                workspace_id,
                path,
            )
        log.info(
            "noop_indexer.delete_file",
            workspace_id=str(workspace_id),
            path=path,
        )

    async def stored_sources(self, *, workspace_id: UUID) -> list[StoredSourceDocument]:
        """M3 : aucun stockage de source — toujours vide."""
        return []
