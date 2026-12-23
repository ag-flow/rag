"""Activation des extracteurs installés : le registre dit ce qui existe, la base
dit ce qui est autorisé."""

from __future__ import annotations

import asyncio

import asyncpg
import structlog

from rag.extraction.contract import ExtractorManifest
from rag.extraction.errors import ExtractorUnavailableError
from rag.extraction.registry import ExtractorRegistry
from rag.schemas.extraction import (
    ExtractorCatalogOut,
    ExtractorOut,
    ExtractorStatus,
    UnavailableModuleOut,
)

log = structlog.get_logger(__name__)


async def db_disabled_extractors(conn: asyncpg.Connection) -> frozenset[str]:
    rows = await conn.fetch("SELECT extractor_slug FROM extractor_settings WHERE NOT enabled")
    return frozenset(r["extractor_slug"] for r in rows)


async def list_extractors(
    conn: asyncpg.Connection, registry: ExtractorRegistry, *, upload_max_bytes: int
) -> ExtractorCatalogOut:
    disabled = await db_disabled_extractors(conn)
    return ExtractorCatalogOut(
        extractors=[
            await _to_out(registry, manifest, enabled=manifest.slug not in disabled)
            for manifest in registry.manifests()
        ],
        unavailable_modules=[
            UnavailableModuleOut(module=u.module, reason=u.reason) for u in registry.unavailable
        ],
        upload_max_bytes=upload_max_bytes,
    )


async def set_extractor_enabled(
    conn: asyncpg.Connection, registry: ExtractorRegistry, *, slug: str, enabled: bool
) -> ExtractorOut:
    manifest = registry.get(slug).manifest
    await conn.execute(
        "INSERT INTO extractor_settings (extractor_slug, enabled) VALUES ($1, $2) "
        "ON CONFLICT (extractor_slug) DO UPDATE SET enabled = EXCLUDED.enabled, updated_at = now()",
        slug,
        enabled,
    )
    log.info("extractor.enabled_set", extractor=slug, enabled=enabled)
    return await _to_out(registry, manifest, enabled=enabled)


async def _to_out(
    registry: ExtractorRegistry, manifest: ExtractorManifest, *, enabled: bool
) -> ExtractorOut:
    try:
        await asyncio.to_thread(registry.check_health, manifest.slug)
        healthy = True
    except ExtractorUnavailableError:
        healthy = False
    return ExtractorOut(
        slug=manifest.slug,
        label=manifest.label,
        version=manifest.version,
        extensions=sorted(manifest.extensions),
        mime_types=sorted(manifest.mime_types),
        capabilities=sorted(manifest.capabilities),
        config_schema=manifest.config_model.model_json_schema(),
        enabled=enabled,
        healthy=healthy,
    )


def extractor_status(
    registry: ExtractorRegistry, disabled: frozenset[str], slug: str
) -> ExtractorStatus:
    """État d'un extracteur référencé par une stratégie, sans relancer sa sonde."""
    if not registry.is_installed(slug):
        return "not_installed"
    return "disabled" if slug in disabled else "available"
