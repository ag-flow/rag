"""Choix de la stratégie d'extraction d'un fichier.

Indépendant du routage de chunking, qui s'exécute ensuite sur le texte extrait.
Chaque refus est une erreur typée : jamais de repli vers une autre stratégie.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

import asyncpg

from rag.extraction.contract import (
    Extractor,
    ExtractorConfig,
    normalize_extension,
    validate_params,
)
from rag.extraction.errors import (
    ExtractionStrategyDisabledError,
    ExtractionStrategyNotFoundError,
    ExtractorDisabledError,
    IncompatibleExtractorError,
    NoExtractionStrategyError,
)
from rag.extraction.registry import ExtractorRegistry
from rag.services.extraction_bindings import db_effective_binding
from rag.services.extraction_catalog import db_disabled_extractors
from rag.services.extraction_strategies import parse_params

Origin = Literal["explicit", "workspace", "global"]


@dataclass(frozen=True)
class ResolvedExtraction:
    strategy_id: UUID
    strategy_slug: str
    extractor: Extractor
    config: ExtractorConfig


async def resolve_strategy_id(
    conn: asyncpg.Connection,
    *,
    workspace_id: UUID | None,
    extension: str,
    strategy_slug: str | None = None,
) -> tuple[UUID, Origin]:
    """Stratégie demandée, sinon association du workspace, sinon association globale."""
    if strategy_slug is not None:
        strategy_id = await conn.fetchval(
            "SELECT id FROM extraction_strategies "
            "WHERE slug = $2 AND (workspace_id IS NULL OR workspace_id = $1) "
            "ORDER BY workspace_id NULLS LAST LIMIT 1",
            workspace_id,
            strategy_slug,
        )
        if strategy_id is None:
            raise ExtractionStrategyNotFoundError(f"stratégie inconnue : {strategy_slug!r}")
        return strategy_id, "explicit"
    normalized = normalize_extension(extension)
    row = await db_effective_binding(conn, workspace_id=workspace_id, extension=normalized)
    if row is None:
        raise NoExtractionStrategyError(f"aucune stratégie d'extraction pour {normalized}")
    return row["strategy_id"], row["binding_scope"]


async def load_extraction(
    conn: asyncpg.Connection,
    registry: ExtractorRegistry,
    *,
    strategy_id: UUID,
    extension: str,
) -> ResolvedExtraction:
    """Charge une stratégie par id et vérifie qu'elle est utilisable maintenant.

    Un job ne porte que l'id : activation, compatibilité et paramètres sont
    revérifiés à l'exécution, car ils ont pu changer depuis l'acceptation.
    """
    row = await conn.fetchrow(
        "SELECT slug, extractor_slug, params, enabled FROM extraction_strategies WHERE id = $1",
        strategy_id,
    )
    if row is None:
        raise ExtractionStrategyNotFoundError(f"stratégie introuvable : {strategy_id}")
    if not row["enabled"]:
        raise ExtractionStrategyDisabledError(f"stratégie désactivée : {row['slug']!r}")
    slug = row["extractor_slug"]
    extractor = registry.get(slug)
    if slug in await db_disabled_extractors(conn):
        raise ExtractorDisabledError(f"extracteur désactivé : {slug!r}")
    normalized = normalize_extension(extension)
    if normalized not in extractor.manifest.extensions:
        raise IncompatibleExtractorError(
            f"l'extracteur {slug!r} ne prend pas en charge {normalized}"
        )
    config = validate_params(extractor.manifest, parse_params(row["params"]))
    return ResolvedExtraction(strategy_id, row["slug"], extractor, config)
