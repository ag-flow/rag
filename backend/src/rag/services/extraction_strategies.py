"""Catalogue des stratégies d'extraction, portées globale et workspace.

Une écriture vise toujours exactement une portée : on ne modifie pas une
stratégie globale depuis un workspace, on la surcharge en créant une stratégie
de même slug.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

import asyncpg
import structlog

from rag.extraction.contract import validate_params
from rag.extraction.errors import (
    ExtractionStrategyInUseError,
    ExtractionStrategyNotFoundError,
    ExtractionStrategySlugConflictError,
    InvalidExtractionStrategyError,
)
from rag.extraction.registry import ExtractorRegistry
from rag.schemas.extraction import (
    ExtractionStrategyCreate,
    ExtractionStrategyOut,
    ExtractionStrategyPatch,
    Scope,
)
from rag.schemas.slug import slugify
from rag.services.extraction_catalog import db_disabled_extractors, extractor_status

log = structlog.get_logger(__name__)

# Espace de noms propre : une stratégie d'extraction ne se confond pas avec une
# stratégie de chunking dans un appel d'API ou un journal.
_SLUG_PREFIX = "extract."

_SELECT = """
    SELECT s.id, s.workspace_id, s.label, s.slug, s.extractor_slug, s.params, s.enabled,
           s.created_at, s.updated_at,
           (SELECT count(*) FROM extraction_extension_bindings b
              WHERE b.strategy_id = s.id)::int AS used_by_extensions
    FROM extraction_strategies s
"""


def parse_params(raw: Any) -> dict[str, Any]:
    """asyncpg rend le JSONB en texte."""
    return json.loads(raw) if isinstance(raw, str) else dict(raw)


def _to_out(
    row: asyncpg.Record, registry: ExtractorRegistry, disabled: frozenset[str]
) -> ExtractionStrategyOut:
    data = dict(row)
    scope: Scope = "global" if data.pop("workspace_id") is None else "workspace"
    data["params"] = parse_params(data["params"])
    status = extractor_status(registry, disabled, data["extractor_slug"])
    return ExtractionStrategyOut(scope=scope, extractor_status=status, **data)


async def list_strategies(
    conn: asyncpg.Connection, registry: ExtractorRegistry, *, workspace_id: UUID | None
) -> list[ExtractionStrategyOut]:
    """Stratégies globales, plus celles du workspace s'il est donné."""
    rows = await conn.fetch(
        _SELECT + "WHERE s.workspace_id IS NULL OR s.workspace_id = $1 "
        "ORDER BY s.slug, s.workspace_id NULLS FIRST",
        workspace_id,
    )
    disabled = await db_disabled_extractors(conn)
    return [_to_out(r, registry, disabled) for r in rows]


async def get_strategy(
    conn: asyncpg.Connection,
    registry: ExtractorRegistry,
    *,
    workspace_id: UUID | None,
    strategy_id: UUID,
) -> ExtractionStrategyOut:
    """Une stratégie d'un autre workspace est introuvable, sans fuite d'existence."""
    row = await conn.fetchrow(
        _SELECT + "WHERE s.id = $2 AND (s.workspace_id IS NULL OR s.workspace_id = $1)",
        workspace_id,
        strategy_id,
    )
    if row is None:
        raise ExtractionStrategyNotFoundError(f"stratégie introuvable : {strategy_id}")
    return _to_out(row, registry, await db_disabled_extractors(conn))


async def create_strategy(
    conn: asyncpg.Connection,
    registry: ExtractorRegistry,
    *,
    workspace_id: UUID | None,
    req: ExtractionStrategyCreate,
) -> ExtractionStrategyOut:
    validate_params(registry.get(req.extractor_slug).manifest, req.params)
    slug = _derive_slug(req.label)
    try:
        strategy_id = await conn.fetchval(
            "INSERT INTO extraction_strategies "
            "(workspace_id, label, slug, extractor_slug, params, enabled) "
            "VALUES ($1, $2, $3, $4, $5::jsonb, $6) RETURNING id",
            workspace_id,
            req.label,
            slug,
            req.extractor_slug,
            json.dumps(req.params),
            req.enabled,
        )
    except asyncpg.UniqueViolationError as exc:
        raise ExtractionStrategySlugConflictError(f"slug déjà utilisé : {slug}") from exc
    log.info("extraction_strategy.created", strategy_id=str(strategy_id), slug=slug)
    return await get_strategy(conn, registry, workspace_id=workspace_id, strategy_id=strategy_id)


def _derive_slug(label: str) -> str:
    base = slugify(label)
    if not base:
        raise InvalidExtractionStrategyError(f"aucun slug dérivable du label {label!r}")
    return _SLUG_PREFIX + base


async def patch_strategy(
    conn: asyncpg.Connection,
    registry: ExtractorRegistry,
    *,
    workspace_id: UUID | None,
    strategy_id: UUID,
    req: ExtractionStrategyPatch,
) -> ExtractionStrategyOut:
    """Divergence VOLONTAIRE avec le chunking : renommer le label ne re-dérive
    pas le slug. Il est l'identifiant stable passé par les clients d'API et la
    clé des surcharges workspace ; le changer casserait les deux en silence."""
    async with conn.transaction():
        row = await conn.fetchrow(
            "SELECT label, extractor_slug, params, enabled FROM extraction_strategies "
            "WHERE id = $2 AND workspace_id IS NOT DISTINCT FROM $1 FOR UPDATE",
            workspace_id,
            strategy_id,
        )
        if row is None:
            raise ExtractionStrategyNotFoundError(f"stratégie introuvable : {strategy_id}")
        params = parse_params(row["params"]) if req.params is None else req.params
        if req.params is not None:
            validate_params(registry.get(row["extractor_slug"]).manifest, params)
        await conn.execute(
            "UPDATE extraction_strategies SET label = $2, params = $3::jsonb, enabled = $4, "
            "updated_at = now() WHERE id = $1",
            strategy_id,
            row["label"] if req.label is None else req.label,
            json.dumps(params),
            row["enabled"] if req.enabled is None else req.enabled,
        )
    log.info("extraction_strategy.updated", strategy_id=str(strategy_id))
    return await get_strategy(conn, registry, workspace_id=workspace_id, strategy_id=strategy_id)


async def delete_strategy(
    conn: asyncpg.Connection, *, workspace_id: UUID | None, strategy_id: UUID
) -> None:
    """La clé étrangère tranche : pas de comptage préalable, qui laisserait
    passer une association créée entre la lecture et la suppression."""
    try:
        deleted = await conn.fetchval(
            "DELETE FROM extraction_strategies "
            "WHERE id = $2 AND workspace_id IS NOT DISTINCT FROM $1 RETURNING id",
            workspace_id,
            strategy_id,
        )
    except asyncpg.ForeignKeyViolationError as exc:
        raise ExtractionStrategyInUseError(
            "stratégie associée à au moins une extension : retirer l'association d'abord"
        ) from exc
    if deleted is None:
        raise ExtractionStrategyNotFoundError(f"stratégie introuvable : {strategy_id}")
    log.info("extraction_strategy.deleted", strategy_id=str(strategy_id))
