"""Vectorisation d'un document qui reprend là où l'essai précédent s'est arrêté."""

from __future__ import annotations

import asyncpg
import structlog

from rag.db.partial_vectors import db_load_partial_vectors, db_save_partial_vectors
from rag.indexer.chunking.hashing import compute_chunk_hash
from rag.indexer.providers.protocol import EmbeddingProvider

log = structlog.get_logger(__name__)


class ResumableEmbedding:
    """Vecteurs d'un document, sauvegardés lot par lot.

    `indexer` (provider/modèle) fait partie de la clé : deux modèles produisent
    des espaces vectoriels incompatibles, leurs vecteurs ne se mélangent pas. Le
    service de repli partage la clé du primaire : la migration 090 lui impose le
    même modèle.
    """

    def __init__(self, pool: asyncpg.Pool, *, path: str, indexer: str, texts: list[str]) -> None:
        self._pool = pool
        self._path = path
        self._indexer = indexer
        self._hashes = [compute_chunk_hash(t) for t in texts]
        self._text_by_hash = dict(zip(self._hashes, texts, strict=True))
        self._vectors: dict[str, list[float]] = {}

    async def db_resume(self) -> None:
        """Recharge les vecteurs laissés par un essai précédent."""
        self._vectors = await db_load_partial_vectors(
            self._pool, path=self._path, indexer=self._indexer
        )
        remaining = len(self.missing_texts())
        if self._vectors:
            log.info(
                "real_indexer.embedding_resumed",
                path=self._path,
                reused=len(self._text_by_hash) - remaining,
                remaining=remaining,
            )

    def missing_texts(self) -> list[str]:
        return [t for h, t in self._text_by_hash.items() if h not in self._vectors]

    async def resolve_missing(self, provider: EmbeddingProvider) -> None:
        """Vectorise ce qui manque. En cas d'échec, les lots aboutis sont gardés."""
        missing = self.missing_texts()
        vectors = await provider.embed_texts(missing, on_batch=self._db_keep)
        self._vectors.update(_by_hash(missing, vectors))

    async def _db_keep(self, texts: list[str], vectors: list[list[float]]) -> None:
        batch = _by_hash(texts, vectors)
        await db_save_partial_vectors(
            self._pool, path=self._path, indexer=self._indexer, vectors=batch
        )
        self._vectors.update(batch)

    def vectors(self) -> list[list[float]]:
        """Un vecteur par texte demandé, dans l'ordre d'origine."""
        return [self._vectors[h] for h in self._hashes]


def _by_hash(texts: list[str], vectors: list[list[float]]) -> dict[str, list[float]]:
    return {compute_chunk_hash(t): v for t, v in zip(texts, vectors, strict=True)}
