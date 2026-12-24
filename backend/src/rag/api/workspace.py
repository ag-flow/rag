from __future__ import annotations

import json as _json
import uuid as _uuid_mod
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse

from rag.api.file_upload import (
    UPLOAD_ERRORS,
    enqueue_file,
    multipart_openapi,
    read_upload,
)
from rag.api.rejection_log import log_rejection
from rag.auth.workspace_auth import (
    OwnerAuthContext,
    require_apikey_owner,
    resolve_apikey_write_workspace,
)
from rag.schemas.file_ingestion import WorkspaceFileOptions
from rag.schemas.workspace import (
    DeleteAsyncResponse,
    DeleteRequest,
    PushAsyncResponse,
    PushRequest,
)
from rag.services.chunking_routing import UnknownStrategySlugError, resolve_caller_strategy
from rag.services.push import normalize_path, reject_unresolved_placeholders


async def _resolve_strategy_id(
    request: Request, pool: asyncpg.Pool, owner_id: str, slug: str | None
) -> UUID | None:
    """Résout un slug de stratégie dans la bibliothèque du caller (mode service,
    spec chunking §5). Introuvable → 422 explicite, pas de repli sur l'extension."""
    if not slug:
        return None
    try:
        record = await resolve_caller_strategy(pool, owner_id=owner_id, slug=slug)
    except UnknownStrategySlugError as exc:
        log_rejection(request, 422, ["strategy: unknown_chunking_strategy"])
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    return record.id


async def _enqueue_push(
    pool: asyncpg.Pool,
    *,
    workspace_id: UUID,
    triggered_by: str,
    path: str,
    content: str,
    title: str | None,
    strategy: str | None,
    strategy_id: UUID | None,
    force: bool,
    correlation_id: str,
    source_url: str | None = None,
) -> str:
    """Enfile un job d'indexation + son payload. `force` bypasse le dedup.

    Un instantané des paramètres de la demande est figé sur le job (migration
    075) : le payload est purgé après traitement, le drill-down IHM doit rester
    capable de montrer ce qui a été demandé."""
    params = {
        "title": title,
        "strategy": strategy,
        "force": force,
        "source_url": source_url,
        "content_bytes": len(content.encode("utf-8")),
        "correlation_id": correlation_id,
    }
    async with pool.acquire() as conn, conn.transaction():
        job_id = await conn.fetchval(
            """
            INSERT INTO index_jobs
                (workspace_id, triggered_by, status, correlation_id, path, params)
            VALUES ($1, $2, 'pending', $3, $4, $5::jsonb)
            RETURNING id
            """,
            workspace_id,
            triggered_by,
            correlation_id,
            path,
            _json.dumps({k: v for k, v in params.items() if v is not None}),
        )
        await conn.execute(
            "INSERT INTO push_job_payloads "
            "(job_id, path, content, title, strategy_id, force, source_url) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7)",
            job_id,
            path,
            content,
            title,
            strategy_id,
            force,
            source_url,
        )
    return str(job_id)


def build_workspace_router() -> APIRouter:
    router = APIRouter(tags=["workspace"])

    @router.post(
        "/index",
        status_code=202,
        tags=["apikey"],
        summary="Indexer un document",
        description="Pousse un document (workspace + path + contenu dans le corps) "
        "pour indexation (chunking + embeddings). Idempotent : contenu et indexeur "
        "inchangés → job 'skipped', sans nouvel embedding ; `title` et `source_url` "
        "sont tout de même mis à jour. Passer `force=true` pour ré-évaluer un "
        "document déjà poussé même à contenu identique (nouvelle stratégie de "
        "chunking ou modèle d'embedding). Une variable de gabarit non substituée est "
        "refusée en 422 `unresolved_template_variable`, avec le champ et les variables "
        "en cause : toute `{variable}` dans `path` ; dans `title`, seulement `{event.…}` "
        "ou un titre réduit à une variable (`/health/{role}` y est donc accepté).",
    )
    async def push_index(
        payload: PushRequest,
        request: Request,
        owner: OwnerAuthContext = Depends(require_apikey_owner),  # noqa: B008
    ) -> Response:
        auth = await resolve_apikey_write_workspace(
            request, owner_id=owner.owner_id, scope=owner.scope, workspace=payload.workspace
        )
        norm_path = normalize_path(payload.path)
        reject_unresolved_placeholders(
            workspace=payload.workspace, path=norm_path, title=payload.title
        )
        correlation_id = str(_uuid_mod.uuid4())
        pool: asyncpg.Pool = request.app.state.pools.config_pool

        strategy_id = await _resolve_strategy_id(request, pool, auth.owner_id, payload.strategy)
        # `force` distingue la ré-évaluation dans l'historique des jobs, tout en
        # passant par la même machinerie (l'exécuteur route les deux pareil).
        job_id = await _enqueue_push(
            pool,
            workspace_id=auth.workspace_id,
            triggered_by="reindex_document" if payload.force else "push",
            path=norm_path,
            content=payload.content,
            title=payload.title,
            strategy=payload.strategy,
            strategy_id=strategy_id,
            force=payload.force,
            correlation_id=correlation_id,
            source_url=payload.source_url,
        )

        body = PushAsyncResponse(job_id=job_id, status="pending")
        return JSONResponse(
            content=body.model_dump(),
            status_code=202,
            headers={"X-Correlation-ID": correlation_id},
        )

    @router.post(
        "/index/file",
        status_code=202,
        response_model=PushAsyncResponse,
        tags=["apikey"],
        summary="Indexer un fichier",
        description="Dépose un fichier (Word, PowerPoint, PDF, image) pour extraction puis "
        "indexation. Tout ce qui est vérifiable l'est avant la mise en file ; les erreurs "
        "d'extraction se lisent ensuite sur le job (`GET /api/v1/jobs/{job_id}?workspace=…`, "
        "`error_message` et `params.extraction`). Le fichier d'origine n'est pas conservé. "
        "Même texte extrait et même indexeur → job `skipped`, sauf `force=true`.",
        openapi_extra=multipart_openapi(WorkspaceFileOptions),
        responses=UPLOAD_ERRORS,
    )
    async def index_file(
        request: Request,
        response: Response,
        owner: OwnerAuthContext = Depends(require_apikey_owner),  # noqa: B008
    ) -> PushAsyncResponse:
        options, uploaded = await read_upload(
            request, WorkspaceFileOptions, max_file_bytes=request.app.state.upload_max_bytes
        )
        request.state.ingestion_target = (options.workspace, options.path or uploaded.name)
        auth = await resolve_apikey_write_workspace(
            request, owner_id=owner.owner_id, scope=owner.scope, workspace=options.workspace
        )
        return await enqueue_file(
            request,
            response,
            workspace=options.workspace,
            workspace_id=auth.workspace_id,
            owner_id=auth.owner_id,
            uploaded=uploaded,
            options=options,
        )

    @router.delete(
        "/index",
        status_code=202,
        tags=["apikey"],
        summary="Supprimer un document",
        description="Supprime un document (workspace + path dans le corps) : "
        "chunks + embeddings + marqueur d'indexation.",
    )
    async def delete_index(
        payload: DeleteRequest,
        request: Request,
        owner: OwnerAuthContext = Depends(require_apikey_owner),  # noqa: B008
    ) -> Response:
        auth = await resolve_apikey_write_workspace(
            request, owner_id=owner.owner_id, scope=owner.scope, workspace=payload.workspace
        )
        norm_path = normalize_path(payload.path)
        correlation_id = str(_uuid_mod.uuid4())
        pool: asyncpg.Pool = request.app.state.pools.config_pool

        async with pool.acquire() as conn, conn.transaction():
            job_id = await conn.fetchval(
                """
                INSERT INTO index_jobs (workspace_id, triggered_by, status, correlation_id, path)
                VALUES ($1, 'delete', 'pending', $2, $3)
                RETURNING id
                """,
                auth.workspace_id,
                correlation_id,
                norm_path,
            )
            await conn.execute(
                "INSERT INTO delete_job_payloads (job_id, path) VALUES ($1, $2)",
                job_id,
                norm_path,
            )

        body = DeleteAsyncResponse(job_id=str(job_id), status="pending")
        return JSONResponse(
            content=body.model_dump(),
            status_code=202,
            headers={"X-Correlation-ID": correlation_id},
        )

    return router
