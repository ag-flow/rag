"""Associations extension → stratégie d'extraction et leur valeur effective.

Règle unique, partagée par l'affichage et la résolution :
1. l'association du workspace prime sur l'association globale ;
2. si la stratégie visée est globale et que le workspace possède une stratégie
   de même slug, c'est cette surcharge qui s'applique.
"""

from __future__ import annotations

from uuid import UUID

import asyncpg
import structlog

from rag.extraction.contract import normalize_extension
from rag.extraction.errors import (
    ExtractionBindingNotFoundError,
    ExtractionStrategyNotFoundError,
    IncompatibleExtractorError,
)
from rag.extraction.registry import ExtractorRegistry
from rag.schemas.extraction import ExtensionBindingOut
from rag.services.extraction_catalog import db_disabled_extractors, extractor_status

log = structlog.get_logger(__name__)

# $1 = workspace (NULL : portée globale seule), $2 = extension (NULL : toutes).
_EFFECTIVE_BINDINGS = """
    SELECT DISTINCT ON (b.extension)
           b.extension,
           CASE WHEN b.workspace_id IS NULL THEN 'global' ELSE 'workspace' END AS binding_scope,
           e.id AS strategy_id, e.slug AS strategy_slug,
           CASE WHEN e.workspace_id IS NULL THEN 'global' ELSE 'workspace' END AS strategy_scope,
           e.enabled AS strategy_enabled, e.extractor_slug
    FROM extraction_extension_bindings b
    JOIN extraction_strategies s ON s.id = b.strategy_id
    LEFT JOIN extraction_strategies o
           ON s.workspace_id IS NULL AND o.workspace_id = $1 AND o.slug = s.slug
    JOIN extraction_strategies e ON e.id = COALESCE(o.id, s.id)
    WHERE (b.workspace_id IS NULL OR b.workspace_id = $1)
      AND ($2::text IS NULL OR b.extension = $2)
    ORDER BY b.extension, b.workspace_id NULLS LAST
"""


async def db_effective_binding(
    conn: asyncpg.Connection, *, workspace_id: UUID | None, extension: str
) -> asyncpg.Record | None:
    return await conn.fetchrow(_EFFECTIVE_BINDINGS, workspace_id, extension)


async def list_bindings(
    conn: asyncpg.Connection, registry: ExtractorRegistry, *, workspace_id: UUID | None
) -> list[ExtensionBindingOut]:
    rows = await conn.fetch(_EFFECTIVE_BINDINGS, workspace_id, None)
    disabled = await db_disabled_extractors(conn)
    return [_to_out(r, registry, disabled) for r in rows]


def _to_out(
    row: asyncpg.Record, registry: ExtractorRegistry, disabled: frozenset[str]
) -> ExtensionBindingOut:
    status = extractor_status(registry, disabled, row["extractor_slug"])
    return ExtensionBindingOut(**dict(row), extractor_status=status)


async def set_binding(
    conn: asyncpg.Connection,
    registry: ExtractorRegistry,
    *,
    workspace_id: UUID | None,
    extension: str,
    strategy_id: UUID,
) -> ExtensionBindingOut:
    normalized = normalize_extension(extension)
    # Le filtre de portée interdit aussi à une association globale de viser une
    # stratégie de workspace, ce que la clé étrangère seule ne sait pas exprimer.
    extractor_slug = await conn.fetchval(
        "SELECT extractor_slug FROM extraction_strategies "
        "WHERE id = $2 AND (workspace_id IS NULL OR workspace_id = $1)",
        workspace_id,
        strategy_id,
    )
    if extractor_slug is None:
        raise ExtractionStrategyNotFoundError(f"stratégie introuvable : {strategy_id}")
    if normalized not in registry.get(extractor_slug).manifest.extensions:
        raise IncompatibleExtractorError(
            f"l'extracteur {extractor_slug!r} ne prend pas en charge {normalized}"
        )
    await _db_upsert_binding(conn, workspace_id, normalized, strategy_id)
    log.info("extraction_binding.set", extension=normalized, strategy_id=str(strategy_id))
    row = await db_effective_binding(conn, workspace_id=workspace_id, extension=normalized)
    if row is None:
        raise ExtractionBindingNotFoundError(f"aucune association pour {normalized}")
    return _to_out(row, registry, await db_disabled_extractors(conn))


async def _db_upsert_binding(
    conn: asyncpg.Connection, workspace_id: UUID | None, extension: str, strategy_id: UUID
) -> None:
    # L'unicité est portée par deux index partiels : la cible du ON CONFLICT doit
    # nommer celui de la portée visée.
    values = (
        "INSERT INTO extraction_extension_bindings (workspace_id, extension, strategy_id) "
        "VALUES ($1, $2, $3) "
    )
    update = "DO UPDATE SET strategy_id = EXCLUDED.strategy_id, updated_at = now()"
    target = (
        "ON CONFLICT (extension) WHERE workspace_id IS NULL "
        if workspace_id is None
        else "ON CONFLICT (workspace_id, extension) WHERE workspace_id IS NOT NULL "
    )
    try:
        await conn.execute(values + target + update, workspace_id, extension, strategy_id)
    except asyncpg.ForeignKeyViolationError as exc:  # stratégie supprimée entre-temps
        raise ExtractionStrategyNotFoundError(f"stratégie introuvable : {strategy_id}") from exc


async def delete_binding(
    conn: asyncpg.Connection, *, workspace_id: UUID | None, extension: str
) -> None:
    normalized = normalize_extension(extension)
    deleted = await conn.fetchval(
        "DELETE FROM extraction_extension_bindings "
        "WHERE extension = $2 AND workspace_id IS NOT DISTINCT FROM $1 RETURNING id",
        workspace_id,
        normalized,
    )
    if deleted is None:
        raise ExtractionBindingNotFoundError(f"aucune association pour {normalized}")
    log.info("extraction_binding.deleted", extension=normalized)
