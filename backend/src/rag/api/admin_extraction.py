from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from rag.api.file_upload import (
    UPLOAD_ERRORS,
    multipart_openapi,
    read_upload,
    to_http_error,
)
from rag.api.workspace_access import require_owned_workspace_id
from rag.auth.bearer import require_master_key_or_authenticated_admin
from rag.auth.owner import get_current_owner_id
from rag.extraction import errors as err
from rag.extraction.registry import ExtractorRegistry
from rag.schemas.extraction import (
    ExtensionBindingOut,
    ExtensionBindingSpec,
    ExtractionFailureOut,
    ExtractionStrategyCreate,
    ExtractionStrategyOut,
    ExtractionStrategyPatch,
    ExtractionTrialOut,
    ExtractorCatalogOut,
    ExtractorOut,
    ExtractorPatch,
)
from rag.schemas.file_ingestion import ExtractionTrialOptions
from rag.services import (
    extraction_bindings,
    extraction_catalog,
    extraction_strategies,
    extraction_trial,
)

router = APIRouter(
    prefix="/api/admin/extraction",
    tags=["extraction"],
    dependencies=[Depends(require_master_key_or_authenticated_admin)],
)

_HTTP_STATUS: dict[type[err.ExtractionError], int] = {
    err.ExtractionStrategyNotFoundError: status.HTTP_404_NOT_FOUND,
    err.ExtractionBindingNotFoundError: status.HTTP_404_NOT_FOUND,
    err.ExtractorNotInstalledError: status.HTTP_404_NOT_FOUND,
    err.ExtractionStrategySlugConflictError: status.HTTP_409_CONFLICT,
    err.ExtractionStrategyInUseError: status.HTTP_409_CONFLICT,
}


def _registry(request: Request) -> ExtractorRegistry:
    registry: ExtractorRegistry = request.app.state.extractors
    return registry


@asynccontextmanager
async def _connection(request: Request) -> AsyncIterator[asyncpg.Connection]:
    """Connexion à la base de config, erreurs du domaine traduites en HTTP."""
    async with request.app.state.pools.config_pool.acquire() as conn:
        try:
            yield conn
        except err.ExtractionError as exc:
            raise HTTPException(
                _HTTP_STATUS.get(type(exc), status.HTTP_422_UNPROCESSABLE_CONTENT),
                {"error": exc.code, "message": str(exc)},
            ) from exc


async def _scope(
    request: Request,
    workspace: str | None = Query(
        default=None,
        description="Nom du workspace visé ; absent = portée globale.",
    ),
) -> UUID | None:
    if workspace is None:
        return None
    pool = request.app.state.pools.config_pool
    return UUID(str(await require_owned_workspace_id(request, workspace, pool)))


WorkspaceScope = Annotated[UUID | None, Depends(_scope)]


@router.get("/extractors", response_model=ExtractorCatalogOut)
async def list_extractors(request: Request) -> ExtractorCatalogOut:
    async with _connection(request) as conn:
        return await extraction_catalog.list_extractors(
            conn, _registry(request), upload_max_bytes=request.app.state.upload_max_bytes
        )


@router.patch("/extractors/{slug}", response_model=ExtractorOut)
async def patch_extractor(slug: str, req: ExtractorPatch, request: Request) -> ExtractorOut:
    async with _connection(request) as conn:
        return await extraction_catalog.set_extractor_enabled(
            conn, _registry(request), slug=slug, enabled=req.enabled
        )


@router.get("/strategies", response_model=list[ExtractionStrategyOut])
async def list_strategies(
    request: Request, workspace_id: WorkspaceScope
) -> list[ExtractionStrategyOut]:
    async with _connection(request) as conn:
        return await extraction_strategies.list_strategies(
            conn, _registry(request), workspace_id=workspace_id
        )


@router.post("/strategies", response_model=ExtractionStrategyOut, status_code=201)
async def create_strategy(
    req: ExtractionStrategyCreate, request: Request, workspace_id: WorkspaceScope
) -> ExtractionStrategyOut:
    async with _connection(request) as conn:
        return await extraction_strategies.create_strategy(
            conn, _registry(request), workspace_id=workspace_id, req=req
        )


@router.get("/strategies/{strategy_id}", response_model=ExtractionStrategyOut)
async def get_strategy(
    strategy_id: UUID, request: Request, workspace_id: WorkspaceScope
) -> ExtractionStrategyOut:
    async with _connection(request) as conn:
        return await extraction_strategies.get_strategy(
            conn, _registry(request), workspace_id=workspace_id, strategy_id=strategy_id
        )


@router.patch("/strategies/{strategy_id}", response_model=ExtractionStrategyOut)
async def patch_strategy(
    strategy_id: UUID,
    req: ExtractionStrategyPatch,
    request: Request,
    workspace_id: WorkspaceScope,
) -> ExtractionStrategyOut:
    async with _connection(request) as conn:
        return await extraction_strategies.patch_strategy(
            conn, _registry(request), workspace_id=workspace_id, strategy_id=strategy_id, req=req
        )


@router.delete("/strategies/{strategy_id}", status_code=204)
async def delete_strategy(
    strategy_id: UUID, request: Request, workspace_id: WorkspaceScope
) -> Response:
    async with _connection(request) as conn:
        await extraction_strategies.delete_strategy(
            conn, workspace_id=workspace_id, strategy_id=strategy_id
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/extensions", response_model=list[ExtensionBindingOut])
async def list_extension_bindings(
    request: Request, workspace_id: WorkspaceScope
) -> list[ExtensionBindingOut]:
    async with _connection(request) as conn:
        return await extraction_bindings.list_bindings(
            conn, _registry(request), workspace_id=workspace_id
        )


@router.put("/extensions/{extension}", response_model=ExtensionBindingOut)
async def set_extension_binding(
    extension: str,
    req: ExtensionBindingSpec,
    request: Request,
    workspace_id: WorkspaceScope,
) -> ExtensionBindingOut:
    async with _connection(request) as conn:
        return await extraction_bindings.set_binding(
            conn,
            _registry(request),
            workspace_id=workspace_id,
            extension=extension,
            strategy_id=req.strategy_id,
        )


@router.delete("/extensions/{extension}", status_code=204)
async def delete_extension_binding(
    extension: str, request: Request, workspace_id: WorkspaceScope
) -> Response:
    async with _connection(request) as conn:
        await extraction_bindings.delete_binding(
            conn, workspace_id=workspace_id, extension=extension
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/test",
    response_model=ExtractionTrialOut,
    summary="Essayer l'extraction d'un fichier",
    description="Extrait le fichier avec la stratégie demandée, ou celle qui s'appliquerait, "
    "et rend le Markdown obtenu. Rien n'est enregistré ni indexé.",
    openapi_extra=multipart_openapi(ExtractionTrialOptions),
    responses=UPLOAD_ERRORS,
)
async def try_extraction(request: Request, workspace_id: WorkspaceScope) -> ExtractionTrialOut:
    options, uploaded = await read_upload(
        request, ExtractionTrialOptions, max_file_bytes=request.app.state.upload_max_bytes
    )
    try:
        return await extraction_trial.try_extraction(
            request.app.state.pools.config_pool,
            request.app.state.file_extraction,
            workspace_id=workspace_id,
            file_name=uploaded.name,
            content=uploaded.content,
            strategy_slug=options.extractor_strategy,
        )
    except err.ExtractionError as exc:
        raise to_http_error(exc) from exc


@router.get(
    "/failures",
    response_model=list[ExtractionFailureOut],
    summary="Dernières extractions en échec",
)
async def list_failures(
    request: Request, workspace_id: WorkspaceScope
) -> list[ExtractionFailureOut]:
    return await extraction_trial.list_recent_failures(
        request.app.state.pools.config_pool,
        owner_id=get_current_owner_id(request),
        workspace_id=workspace_id,
    )
