"""Titre et lien d'origine d'un document indexé (base config)."""

from __future__ import annotations

from uuid import UUID

import asyncpg


async def update_document_metadata(
    pool: asyncpg.Pool,
    *,
    workspace_id: UUID,
    path: str,
    title: str | None,
    source_url: str | None,
) -> None:
    # `indexed_at` reste intact : il date les vecteurs, pas les métadonnées.
    await pool.execute(
        "UPDATE indexed_documents SET title = $3, source_url = COALESCE($4, source_url) "
        "WHERE workspace_id = $1 AND path = $2",
        workspace_id,
        path,
        title,
        source_url,
    )
