"""Contenu d'un job d'indexation de document, qu'il arrive en texte ou en fichier."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import asyncpg
import structlog

from rag.extraction.contract import SourceFile
from rag.extraction.document import ExtractedDocument
from rag.extraction.errors import ExtractedTextTooLargeError, ExtractionError
from rag.extraction.markdown import render_document
from rag.extraction.runner import FileExtraction, extraction_report
from rag.schemas.sync import JobToProcess
from rag.schemas.workspace import CONTENT_MAX_BYTES
from rag.services.extraction_routing import load_extraction
from rag.services.file_ingestion import JOB_TRIGGER

log = structlog.get_logger(__name__)


@dataclass(frozen=True)
class DocumentPayload:
    """Document prêt à indexer. `content` None : fichier reconnu mais sans texte."""

    path: str
    content: str | None
    title: str | None
    strategy_id: UUID | None
    force: bool
    source_url: str | None


async def resolve_job_document(
    pool: asyncpg.Pool, job: JobToProcess, extraction: FileExtraction | None
) -> DocumentPayload:
    if job.triggered_by != JOB_TRIGGER:
        return await _db_load_push(pool, job.job_id)
    if extraction is None:
        raise RuntimeError("extraction de fichiers non configurée sur ce worker")
    return await _extract_file(pool, job, extraction)


async def settle_payload(
    pool: asyncpg.Pool, job: JobToProcess, document: DocumentPayload | None, *, failed: bool
) -> None:
    """Range le contenu d'un job terminé.

    En échec, le texte est gardé : c'est la seule copie de la dernière version,
    sans elle le document ne pourrait plus être réindexé. Un fichier n'est gardé
    que sous forme de texte extrait. Au plus une version en échec par chemin."""
    async with pool.acquire() as conn, conn.transaction():
        if failed and document is not None and document.content is not None:
            await conn.execute(
                "INSERT INTO push_job_payloads "
                "(job_id, path, content, title, strategy_id, force, source_url) "
                "VALUES ($1, $2, $3, $4, $5, $6, $7) ON CONFLICT (job_id) DO NOTHING",
                job.job_id,
                document.path,
                document.content,
                document.title,
                document.strategy_id,
                document.force,
                document.source_url,
            )
        else:
            await conn.execute("DELETE FROM push_job_payloads WHERE job_id=$1", job.job_id)
        await conn.execute("DELETE FROM file_job_payloads WHERE job_id=$1", job.job_id)
        if document is not None:
            await purge_failed_payloads(conn, job, document.path)


async def purge_failed_payloads(
    conn: asyncpg.Connection | asyncpg.Pool, job: JobToProcess, path: str
) -> None:
    """Retire les contenus en échec de `path` que ce job rend caducs."""
    await conn.execute(
        "DELETE FROM push_job_payloads p USING index_jobs old, index_jobs cur "
        "WHERE cur.id = $1 AND old.id = p.job_id AND old.workspace_id = cur.workspace_id "
        "AND p.path = $2 AND old.status = 'error' AND old.created_at < cur.created_at",
        job.job_id,
        path,
    )


async def _db_load_push(pool: asyncpg.Pool, job_id: UUID) -> DocumentPayload:
    row = await pool.fetchrow(
        "SELECT path, content, title, strategy_id, force, source_url "
        "FROM push_job_payloads WHERE job_id=$1",
        job_id,
    )
    if row is None:
        raise RuntimeError(f"push_job_payloads not found for job {job_id}")
    return DocumentPayload(**dict(row))


async def _extract_file(
    pool: asyncpg.Pool, job: JobToProcess, extraction: FileExtraction
) -> DocumentPayload:
    row = await pool.fetchrow("SELECT * FROM file_job_payloads WHERE job_id=$1", job.job_id)
    if row is None:
        raise RuntimeError(f"file_job_payloads not found for job {job.job_id}")
    started = time.monotonic()
    context = {
        "job_id": str(job.job_id),
        "workspace": job.workspace_name,
        "extension": row["extension"],
        "size_bytes": len(row["content"]),
    }
    try:
        document = await _run_extractor(pool, row, extraction)
        content = render_document(document) if document.textual else None
        # Même plafond que le texte poussé : au-delà, le chunking et les embeddings
        # n'ont jamais été dimensionnés.
        if content is not None and len(content.encode("utf-8")) > CONTENT_MAX_BYTES:
            raise ExtractedTextTooLargeError("le texte extrait dépasse 5 Mo")
    except ExtractionError as exc:
        log.warning("file_job.extraction_failed", code=exc.code, **context)
        report = {"status": "error", "error": exc.code, "message": str(exc)}
        await _db_record(pool, job.job_id, report)
        raise
    await _db_record(pool, job.job_id, extraction_report(document))
    log.info(
        "file_job.extracted",
        extractor=document.extractor_slug,
        extractor_version=document.extractor_version,
        duration_ms=int((time.monotonic() - started) * 1000),
        notices=[n.code for n in document.notices],
        textual=document.textual,
        **context,
    )
    return DocumentPayload(
        path=row["path"],
        content=content,
        title=row["title"],
        strategy_id=row["chunking_strategy_id"],
        force=row["force"],
        source_url=row["source_url"],
    )


async def _run_extractor(
    pool: asyncpg.Pool, row: asyncpg.Record, extraction: FileExtraction
) -> ExtractedDocument:
    async with pool.acquire() as conn:
        resolved = await load_extraction(
            conn,
            extraction.registry,
            strategy_id=row["extraction_strategy_id"],
            extension=row["extension"],
        )
    source = SourceFile(name=row["file_name"], extension=row["extension"], content=row["content"])
    return await extraction.run(resolved.extractor.manifest.slug, source, resolved.config)


async def _db_record(pool: asyncpg.Pool, job_id: UUID, report: dict[str, Any]) -> None:
    """Résultat d'extraction figé sur le job : le fichier, lui, va disparaître."""
    await pool.execute(
        "UPDATE index_jobs SET params = COALESCE(params, '{}'::jsonb) "
        "|| jsonb_build_object('extraction', $2::jsonb) WHERE id=$1",
        job_id,
        json.dumps(report),
    )
