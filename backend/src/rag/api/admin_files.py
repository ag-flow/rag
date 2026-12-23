from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from rag.api.file_upload import UPLOAD_ERRORS, enqueue_file, multipart_openapi, read_upload
from rag.api.workspace_access import require_owned_workspace_id
from rag.auth.bearer import require_master_key_or_authenticated_admin
from rag.auth.owner import get_current_owner_id
from rag.schemas.file_ingestion import FileOptions
from rag.schemas.workspace import PushAsyncResponse

router = APIRouter(
    prefix="/api/admin/workspaces",
    tags=["workspaces"],
    dependencies=[Depends(require_master_key_or_authenticated_admin)],
)


@router.post(
    "/{name}/files",
    status_code=202,
    summary="Déposer un fichier dans un workspace",
    description="Même traitement que `POST /api/v1/index/file`, avec la session de l'IHM.",
    openapi_extra=multipart_openapi(FileOptions),
    responses=UPLOAD_ERRORS,
)
async def upload_file(name: str, request: Request, response: Response) -> PushAsyncResponse:
    # Visibilité vérifiée avant de lire le corps.
    pool = request.app.state.pools.config_pool
    workspace_id = UUID(str(await require_owned_workspace_id(request, name, pool)))
    options, uploaded = await read_upload(
        request, FileOptions, max_file_bytes=request.app.state.upload_max_bytes
    )
    return await enqueue_file(
        request,
        response,
        workspace=name,
        workspace_id=workspace_id,
        owner_id=get_current_owner_id(request),
        uploaded=uploaded,
        options=options,
    )
