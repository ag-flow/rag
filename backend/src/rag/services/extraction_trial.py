"""Essai d'extraction et erreurs récentes, pour l'écran d'administration."""

from __future__ import annotations

import asyncio
import json
import time
from uuid import UUID

import asyncpg

from rag.extraction.contract import SourceFile
from rag.extraction.detection import verify_content
from rag.extraction.markdown import render_document
from rag.extraction.runner import FileExtraction, extraction_report
from rag.schemas.extraction import ExtractionFailureOut, ExtractionTrialOut
from rag.services.extraction_routing import load_extraction, resolve_strategy_id
from rag.services.file_ingestion import JOB_TRIGGER, file_extension

_PREVIEW_CHARS = 20_000
_FAILURES_LIMIT = 20
# Un essai coûte autant qu'un job : sans borne, quelques clics suffiraient à
# prendre la mémoire réservée au worker.
_SLOTS = asyncio.Semaphore(1)


async def try_extraction(
    pool: asyncpg.Pool,
    extraction: FileExtraction,
    *,
    workspace_id: UUID | None,
    file_name: str,
    content: bytes,
    strategy_slug: str | None,
) -> ExtractionTrialOut:
    """Extrait sans rien enregistrer ni indexer, avec la config qui s'appliquerait."""
    extension = file_extension(file_name)
    async with pool.acquire() as conn:
        strategy_id, origin = await resolve_strategy_id(
            conn, workspace_id=workspace_id, extension=extension, strategy_slug=strategy_slug
        )
        resolved = await load_extraction(
            conn, extraction.registry, strategy_id=strategy_id, extension=extension
        )
    await asyncio.to_thread(verify_content, extension, content)
    started = time.monotonic()
    async with _SLOTS:
        document = await extraction.run(
            resolved.extractor.manifest.slug,
            SourceFile(name=file_name, extension=extension, content=content),
            resolved.config,
        )
    markdown = render_document(document)
    return ExtractionTrialOut(
        strategy_slug=resolved.strategy_slug,
        strategy_origin=origin,
        duration_ms=int((time.monotonic() - started) * 1000),
        report=extraction_report(document),
        markdown=markdown[:_PREVIEW_CHARS],
        truncated=len(markdown) > _PREVIEW_CHARS,
    )


async def list_recent_failures(
    pool: asyncpg.Pool, *, owner_id: str | None, workspace_id: UUID | None
) -> list[ExtractionFailureOut]:
    """Derniers fichiers en échec, parmi les workspaces visibles par ce owner."""
    rows = await pool.fetch(
        "SELECT j.id AS job_id, w.name AS workspace_name, j.path, j.finished_at, "
        "j.params->'extraction' AS extraction "
        "FROM index_jobs j JOIN workspaces w ON w.id = j.workspace_id "
        "WHERE j.triggered_by = $1 AND (w.owner_id IS NULL OR w.owner_id = $2) "
        "AND ($3::uuid IS NULL OR w.id = $3) "
        "AND j.params->'extraction' ? 'error' "
        "ORDER BY j.created_at DESC LIMIT $4",
        JOB_TRIGGER,
        owner_id,
        workspace_id,
        _FAILURES_LIMIT,
    )
    failures = []
    for row in rows:
        report = json.loads(row["extraction"])
        failures.append(
            ExtractionFailureOut(
                job_id=row["job_id"],
                workspace_name=row["workspace_name"],
                path=row["path"],
                finished_at=row["finished_at"],
                error=report["error"],
                message=report["message"],
            )
        )
    return failures
