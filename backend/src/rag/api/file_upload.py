"""Lecture bornée d'un dépôt de fichier multipart, commune à l'API et à l'IHM."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

import structlog
from fastapi import HTTPException, Request, Response, status
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ValidationError
from starlette.datastructures import UploadFile
from starlette.types import Message

from rag.api.rejection_log import log_rejection
from rag.extraction import errors as err
from rag.schemas.file_ingestion import FileOptions
from rag.schemas.workspace import PushAsyncResponse
from rag.services.chunking_routing import UnknownStrategySlugError
from rag.services.file_ingestion import accept_file

log = structlog.get_logger(__name__)

_FILE_FIELD = "file"
_MAX_FIELDS = 10
# Place des champs texte et des en-têtes multipart autour du fichier.
_FORM_OVERHEAD_BYTES = 64 * 1024

_UNSUPPORTED = (
    err.UnsupportedFormatError,
    err.NoExtractionStrategyError,
    err.FileTypeMismatchError,
    err.IncompatibleExtractorError,
    err.InvalidExtensionError,
)


@dataclass(frozen=True)
class UploadedFile:
    name: str
    declared_mime: str | None
    content: bytes


def to_http_error(exc: err.ExtractionError) -> HTTPException:
    if isinstance(exc, err.FileTooLargeError):
        code = status.HTTP_413_CONTENT_TOO_LARGE
    elif isinstance(exc, _UNSUPPORTED):
        code = status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
    else:
        code = status.HTTP_422_UNPROCESSABLE_CONTENT
    return HTTPException(code, {"error": exc.code, "message": str(exc)})


async def read_upload[T: BaseModel](
    request: Request, options_model: type[T], *, max_file_bytes: int
) -> tuple[T, UploadedFile]:
    """Lit le formulaire en coupant dès que la limite est franchie.

    À appeler APRÈS l'authentification : un paramètre `UploadFile` de FastAPI
    ferait lire tout le corps avant toute vérification, sans borne.
    """
    limited = _limit_body(request, max_file_bytes)
    async with limited.form(max_files=1, max_fields=_MAX_FIELDS) as form:
        upload = form.get(_FILE_FIELD)
        if not isinstance(upload, UploadFile) or not upload.filename:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                {"error": "file_missing", "message": f"champ fichier {_FILE_FIELD!r} attendu"},
            )
        content = await upload.read()
        if len(content) > max_file_bytes:
            raise _too_large(max_file_bytes)
        fields = {key: value for key, value in form.items() if key != _FILE_FIELD}
        try:
            options = options_model.model_validate(fields)
        except ValidationError as exc:
            raise RequestValidationError(exc.errors(include_url=False)) from exc
        return options, UploadedFile(upload.filename, upload.content_type, content)


async def enqueue_file(
    request: Request,
    response: Response,
    *,
    workspace: str,
    workspace_id: UUID,
    owner_id: str,
    uploaded: UploadedFile,
    options: FileOptions,
) -> PushAsyncResponse:
    """Accepte le fichier et traduit les refus du domaine en réponses HTTP."""
    try:
        accepted = await accept_file(
            request.app.state.pools.config_pool,
            request.app.state.extractors,
            workspace=workspace,
            workspace_id=workspace_id,
            owner_id=owner_id,
            file_name=uploaded.name,
            declared_mime=uploaded.declared_mime,
            content=uploaded.content,
            options=options,
        )
    except err.ExtractionError as exc:
        log.warning("file_ingestion.rejected", workspace=workspace, code=exc.code)
        raise to_http_error(exc) from exc
    except UnknownStrategySlugError as exc:
        log_rejection(request, 422, ["chunking_strategy: unknown_chunking_strategy"])
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            {"error": "unknown_chunking_strategy", "message": str(exc)},
        ) from exc
    response.headers["X-Correlation-ID"] = accepted.correlation_id
    return PushAsyncResponse(job_id=str(accepted.job_id))


def _too_large(max_file_bytes: int) -> HTTPException:
    megabytes = max_file_bytes / (1024 * 1024)
    return to_http_error(err.FileTooLargeError(f"le fichier dépasse {megabytes:g} Mo"))


def _limit_body(request: Request, max_file_bytes: int) -> Request:
    limit = max_file_bytes + _FORM_OVERHEAD_BYTES
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        raise _too_large(max_file_bytes)
    received = 0

    # Content-Length peut manquer (envoi par morceaux) : on compte aussi le reçu.
    async def receive() -> Message:
        nonlocal received
        message = await request.receive()
        received += len(message.get("body", b""))
        if received > limit:
            raise _too_large(max_file_bytes)
        return message

    return Request(request.scope, receive)


def multipart_openapi(options_model: type[BaseModel]) -> dict[str, Any]:
    """Corps multipart déclaré à la main, puisque FastAPI ne le lit pas lui-même."""
    schema = options_model.model_json_schema()
    schema["properties"][_FILE_FIELD] = {
        "type": "string",
        "contentMediaType": "application/octet-stream",
        "description": "Fichier (.docx, .pptx, .pdf, .png, .jpg, .jpeg par défaut).",
    }
    schema["required"] = [*schema.get("required", []), _FILE_FIELD]
    return {
        "requestBody": {"required": True, "content": {"multipart/form-data": {"schema": schema}}}
    }


UPLOAD_ERRORS: dict[int | str, dict[str, Any]] = {
    413: {"description": "Fichier trop volumineux (`file_too_large`)."},
    415: {
        "description": "Format non pris en charge ou contenu incohérent : `format_unsupported`, "
        "`no_extraction_strategy`, `file_type_mismatch`, `extractor_incompatible`, "
        "`invalid_extension`."
    },
    422: {
        "description": "Demande ou fichier invalide : `file_missing`, `file_empty`, "
        "`file_protected`, `file_invalid`, `archive_limit_exceeded`, `invalid_path`, "
        "`extraction_strategy_not_found`, `extraction_strategy_disabled`, "
        "`extractor_disabled`, `extractor_not_installed`, `unknown_chunking_strategy`."
    },
}
