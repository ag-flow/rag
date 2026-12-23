"""Réindexation d'un seul document, depuis le contenu que le serveur détient."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID, uuid4

import asyncpg
import structlog

from rag.db.source_documents import get_source_document
from rag.services.chunking_routing import fetch_caller_strategy

log = structlog.get_logger(__name__)

_CONTENT_TRIGGERS = ("push", "file", "reindex_document")

Outcome = Literal["queued", "restarted", "already_running"]


class DocumentNotStoredError(Exception):
    """Aucun contenu poussé n'est conservé sous ce chemin."""


class LatestContentLostError(Exception):
    """La dernière version reçue a échoué sans que son contenu ait été gardé."""

    def __init__(self, job_id: UUID, error_message: str | None) -> None:
        super().__init__(error_message or "")
        self.job_id = job_id
        self.error_message = error_message


@dataclass(frozen=True)
class ReindexRequest:
    job_id: UUID
    outcome: Outcome


@dataclass(frozen=True)
class _Content:
    content: str
    title: str | None
    source_url: str | None
    strategy: str | None
    strategy_id: UUID | None


async def request_document_reindex(
    config_pool: asyncpg.Pool,
    ws_pool: asyncpg.Pool,
    *,
    workspace_id: UUID,
    owner_id: str,
    path: str,
) -> ReindexRequest:
    """Enfile la réindexation forcée de la dernière version connue de `path`.

    Un job déjà en attente porte cette version : il est relancé sans délai
    plutôt que doublé. Lève `DocumentNotStoredError`, `LatestContentLostError`
    ou `UnknownStrategySlugError`.
    """
    async with config_pool.acquire() as conn, conn.transaction():
        # Bloque l'insertion concurrente de jobs sur ce workspace (leur FK prend
        # un verrou partagé) : un push arrivé entre la lecture et l'écriture
        # serait sinon écrasé par une version plus ancienne.
        await conn.execute("SELECT 1 FROM workspaces WHERE id = $1 FOR UPDATE", workspace_id)
        latest = await conn.fetchrow(
            "SELECT id, triggered_by, status, error_message, params FROM index_jobs "
            "WHERE workspace_id = $1 AND path = $2 ORDER BY created_at DESC LIMIT 1",
            workspace_id,
            path,
        )
        if latest is not None and latest["triggered_by"] == "delete":
            if latest["status"] != "error":
                raise DocumentNotStoredError(path)
        elif latest is not None and latest["status"] == "running":
            return ReindexRequest(latest["id"], "already_running")
        elif latest is not None and latest["status"] == "pending":
            # Le délai entre tentatives atteint plusieurs heures après une panne.
            await conn.execute(
                "UPDATE index_jobs SET retry_after = NULL, retry_count = 0 "
                "WHERE id = $1 AND status = 'pending'",
                latest["id"],
            )
            return ReindexRequest(latest["id"], "restarted")
        elif latest is not None and latest["status"] == "error":
            failed = await _failed_content(conn, latest)
            return ReindexRequest(await _enqueue(conn, workspace_id, path, failed), "queued")
        stored = await _stored_content(conn, ws_pool, workspace_id, owner_id, path)
        return ReindexRequest(await _enqueue(conn, workspace_id, path, stored), "queued")


async def _failed_content(conn: asyncpg.Connection, job: asyncpg.Record) -> _Content:
    row = await conn.fetchrow(
        "SELECT content, title, source_url, strategy_id FROM push_job_payloads WHERE job_id = $1",
        job["id"],
    )
    if row is None:
        # Ne pas se rabattre sur la version indexée : elle est périmée, et la
        # réindexer ferait passer le document pour à jour.
        raise LatestContentLostError(job["id"], job["error_message"])
    return _Content(strategy=_params(job).get("strategy"), **dict(row))


async def _stored_content(
    conn: asyncpg.Connection,
    ws_pool: asyncpg.Pool,
    workspace_id: UUID,
    owner_id: str,
    path: str,
) -> _Content:
    row = await get_source_document(ws_pool, path)
    if row is None:
        raise DocumentNotStoredError(path)
    # La stratégie demandée au push n'est pas gardée avec le contenu : sans elle,
    # la réindexation changerait silencieusement le découpage.
    last = await conn.fetchrow(
        "SELECT params FROM index_jobs WHERE workspace_id = $1 AND path = $2 "
        "AND status = 'done' AND triggered_by = ANY($3::text[]) "
        "ORDER BY created_at DESC LIMIT 1",
        workspace_id,
        path,
        list(_CONTENT_TRIGGERS),
    )
    slug = _params(last).get("strategy") if last is not None else None
    strategy_id = None
    if slug:
        strategy_id = (await fetch_caller_strategy(conn, owner_id=owner_id, slug=slug)).id
    return _Content(
        content=row["content"],
        title=row["title"],
        source_url=row["source_url"],
        strategy=slug,
        strategy_id=strategy_id,
    )


async def _enqueue(
    conn: asyncpg.Connection, workspace_id: UUID, path: str, document: _Content
) -> UUID:
    correlation_id = str(uuid4())
    params = {
        "title": document.title,
        "strategy": document.strategy,
        "force": True,
        "source_url": document.source_url,
        "content_bytes": len(document.content.encode("utf-8")),
        "correlation_id": correlation_id,
    }
    job_id: UUID = await conn.fetchval(
        "INSERT INTO index_jobs "
        "(workspace_id, triggered_by, status, correlation_id, path, params) "
        "VALUES ($1, 'reindex_document', 'pending', $2, $3, $4::jsonb) RETURNING id",
        workspace_id,
        correlation_id,
        path,
        json.dumps({k: v for k, v in params.items() if v is not None}),
    )
    await conn.execute(
        "INSERT INTO push_job_payloads "
        "(job_id, path, content, title, strategy_id, force, source_url) "
        "VALUES ($1, $2, $3, $4, $5, TRUE, $6)",
        job_id,
        path,
        document.content,
        document.title,
        document.strategy_id,
        document.source_url,
    )
    log.info("document_reindex.queued", workspace_id=str(workspace_id), job_id=str(job_id))
    return job_id


def _params(job: asyncpg.Record) -> dict[str, Any]:
    raw = job["params"]
    return dict(json.loads(raw)) if raw else {}
