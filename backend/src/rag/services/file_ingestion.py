"""Acceptation d'un fichier : tout ce qui peut être refusé l'est avant la file."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from pathlib import PurePosixPath
from uuid import UUID, uuid4

import asyncpg
import structlog

from rag.extraction.contract import ExtractorManifest, normalize_extension
from rag.extraction.detection import verify_content
from rag.extraction.errors import FileTypeMismatchError
from rag.extraction.registry import ExtractorRegistry
from rag.schemas.file_ingestion import FileOptions
from rag.services.chunking_routing import resolve_caller_strategy
from rag.services.extraction_routing import (
    ResolvedExtraction,
    load_extraction,
    resolve_strategy_id,
)
from rag.services.push import normalize_path, reject_unresolved_placeholders

log = structlog.get_logger(__name__)

JOB_TRIGGER = "file"
# Ce qu'envoient les clients qui ne connaissent pas le type : aucune information.
_UNSPECIFIED_MIME = {"", "application/octet-stream", "binary/octet-stream"}


@dataclass(frozen=True)
class AcceptedFile:
    job_id: UUID
    correlation_id: str
    path: str


async def accept_file(
    pool: asyncpg.Pool,
    registry: ExtractorRegistry,
    *,
    workspace: str,
    workspace_id: UUID,
    owner_id: str,
    file_name: str,
    declared_mime: str | None,
    content: bytes,
    options: FileOptions,
) -> AcceptedFile:
    """Vérifie le fichier, lie les deux stratégies et enfile le job.

    Lève `ExtractionError` ou `UnknownStrategySlugError`. Les ids sont liés ici
    pour que le job n'exécute pas autre chose que ce qui a été accepté.
    """
    base_name = normalize_path(_base_name(file_name))
    extension = file_extension(base_name)
    path = normalize_path(options.path) if options.path else base_name
    reject_unresolved_placeholders(workspace=workspace, path=path, title=options.title)
    extraction = await _resolve_extraction(pool, registry, workspace_id, extension, options)
    _check_declared_mime(extraction.extractor.manifest, declared_mime)
    # Lecture d'archive : du CPU sur une entrée non fiable, hors de la boucle.
    await asyncio.to_thread(verify_content, extension, content)
    chunking_strategy_id = None
    if options.chunking_strategy:
        chunking = await resolve_caller_strategy(
            pool, owner_id=owner_id, slug=options.chunking_strategy
        )
        chunking_strategy_id = chunking.id
    correlation_id = str(uuid4())
    params = {
        "title": options.title,
        "strategy": options.chunking_strategy,
        "extractor_strategy": extraction.strategy_slug,
        "force": options.force,
        "source_url": options.source_url,
        "file_name": base_name,
        "content_bytes": len(content),
        "correlation_id": correlation_id,
    }
    async with pool.acquire() as conn, conn.transaction():
        job_id: UUID = await conn.fetchval(
            "INSERT INTO index_jobs "
            "(workspace_id, triggered_by, status, correlation_id, path, params) "
            "VALUES ($1, $2, 'pending', $3, $4, $5::jsonb) RETURNING id",
            workspace_id,
            JOB_TRIGGER,
            correlation_id,
            path,
            json.dumps({k: v for k, v in params.items() if v is not None}),
        )
        await conn.execute(
            "INSERT INTO file_job_payloads (job_id, path, file_name, extension, content, title, "
            "extraction_strategy_id, chunking_strategy_id, force, source_url) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)",
            job_id,
            path,
            base_name,
            extension,
            content,
            options.title,
            extraction.strategy_id,
            chunking_strategy_id,
            options.force,
            options.source_url,
        )
    log.info(
        "file_ingestion.accepted",
        workspace=workspace,
        job_id=str(job_id),
        extension=extension,
        size_bytes=len(content),
        extraction_strategy=extraction.strategy_slug,
    )
    return AcceptedFile(job_id, correlation_id, path)


def file_extension(file_name: str) -> str:
    return normalize_extension(PurePosixPath(file_name).suffix)


def _base_name(file_name: str) -> str:
    """Nom seul : d'anciens navigateurs envoient le chemin local complet."""
    return PurePosixPath(file_name.replace("\\", "/")).name


async def _resolve_extraction(
    pool: asyncpg.Pool,
    registry: ExtractorRegistry,
    workspace_id: UUID,
    extension: str,
    options: FileOptions,
) -> ResolvedExtraction:
    async with pool.acquire() as conn:
        strategy_id, _ = await resolve_strategy_id(
            conn,
            workspace_id=workspace_id,
            extension=extension,
            strategy_slug=options.extractor_strategy,
        )
        return await load_extraction(conn, registry, strategy_id=strategy_id, extension=extension)


def _check_declared_mime(manifest: ExtractorManifest, declared: str | None) -> None:
    mime = (declared or "").split(";", 1)[0].strip().lower()
    if mime not in _UNSPECIFIED_MIME and mime not in manifest.mime_types:
        raise FileTypeMismatchError("le type déclaré ne correspond pas à l'extension du fichier")
