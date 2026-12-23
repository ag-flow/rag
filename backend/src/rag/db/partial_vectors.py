"""Table workspace `partial_vectors` — vecteurs d'un document pas encore indexé.

Alimentée au fil de la vectorisation, relue à l'essai suivant, purgée quand le
document est indexé ou supprimé (migration workspace 007).
"""

from __future__ import annotations

from collections.abc import Mapping

import asyncpg
from pgvector.asyncpg import register_vector


async def db_load_partial_vectors(
    pool: asyncpg.Pool, *, path: str, indexer: str
) -> dict[str, list[float]]:
    """Vecteurs déjà calculés pour `path` par cet indexeur, par hash de chunk."""
    async with pool.acquire() as conn:
        await register_vector(conn)
        rows = await conn.fetch(
            "SELECT chunk_hash, embedding FROM partial_vectors WHERE path=$1 AND indexer=$2",
            path,
            indexer,
        )
    return {r["chunk_hash"]: r["embedding"].tolist() for r in rows}


async def db_save_partial_vectors(
    pool: asyncpg.Pool, *, path: str, indexer: str, vectors: Mapping[str, list[float]]
) -> None:
    async with pool.acquire() as conn:
        await register_vector(conn)
        await conn.executemany(
            "INSERT INTO partial_vectors (path, indexer, chunk_hash, embedding) "
            "VALUES ($1, $2, $3, $4) ON CONFLICT DO NOTHING",
            [(path, indexer, chunk_hash, vector) for chunk_hash, vector in vectors.items()],
        )


async def db_delete_partial_vectors(pool: asyncpg.Pool, path: str) -> None:
    await pool.execute("DELETE FROM partial_vectors WHERE path=$1", path)
