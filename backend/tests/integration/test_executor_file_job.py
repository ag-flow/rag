from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import UUID

import asyncpg
import pytest

from rag.db.migrations import run_migrations
from rag.extraction.registry import ExtractorRegistry, load_registry
from rag.extraction.runner import FileExtraction
from rag.extraction.sandbox import ExtractionLimits
from rag.indexer.noop import NoOpIndexer
from rag.schemas.file_ingestion import FileOptions
from rag.services.extraction_catalog import set_extractor_enabled
from rag.services.file_ingestion import accept_file
from rag.sync import job_payloads
from rag.sync.executor import execute_next_pending_job
from rag.sync.recovery import reset_stale_running_jobs
from rag.sync.repo_storage import RepoStorage
from tests.extraction_samples.files import SCANNED, make_docx, make_pdf, make_png, pdf_text
from tests.integration._workspace_seed import seed_workspace

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"
REGISTRY = load_registry()
OWNER = "a" * 64
LONG = "Une phrase nettement plus longue que le minimum"
DOCX = make_docx(lambda d: d.add_paragraph("Bonjour"))


class _Resolver:
    async def resolve_with_retry(self, ref: str) -> str:
        return "tok"


class _ClientProvider:
    async def get_default_vault_name(self) -> str | None:
        return "rag"


class RecordingIndexer(NoOpIndexer):
    def __init__(self, pool: asyncpg.Pool) -> None:
        super().__init__(pool)
        self.indexed: list[dict[str, Any]] = []
        self.deleted: list[str] = []

    async def index_file(self, **kwargs: Any) -> Any:
        self.indexed.append(kwargs)
        return await super().index_file(**kwargs)

    async def delete_file(self, *, workspace_id: UUID, path: str) -> None:
        self.deleted.append(path)
        await super().delete_file(workspace_id=workspace_id, path=path)


class Worker:
    def __init__(self, pool: asyncpg.Pool, workspace_id: UUID, storage: RepoStorage) -> None:
        self.pool = pool
        self.workspace_id = workspace_id
        self.indexer = RecordingIndexer(pool)
        self._storage = storage

    async def drop(self, file_name: str, content: bytes, **options: Any) -> UUID:
        accepted = await accept_file(
            self.pool,
            REGISTRY,
            workspace="ws_file",
            workspace_id=self.workspace_id,
            owner_id=OWNER,
            file_name=file_name,
            declared_mime=None,
            content=content,
            options=FileOptions(**options),
        )
        return accepted.job_id

    async def run(self, registry: ExtractorRegistry = REGISTRY) -> None:
        limits = ExtractionLimits(timeout_seconds=30, memory_bytes=1024**3)
        assert await execute_next_pending_job(
            config_pool=self.pool,
            storage=self._storage,
            indexer=self.indexer,
            resolver=_Resolver(),
            client_provider=_ClientProvider(),
            file_extraction=FileExtraction(registry=registry, limits=limits),
        )

    async def process(self, file_name: str, content: bytes, **options: Any) -> dict[str, Any]:
        """Dépose, traite, et rend le job final avec son rapport d'extraction."""
        job_id = await self.drop(file_name, content, **options)
        await self.run()
        return await self.job(job_id)

    async def job(self, job_id: UUID) -> dict[str, Any]:
        row = await self.pool.fetchrow("SELECT * FROM index_jobs WHERE id = $1", job_id)
        job = dict(row)
        job["extraction"] = json.loads(job["params"]).get("extraction")
        return job

    async def payload_count(self) -> int:
        count: int = await self.pool.fetchval("SELECT count(*) FROM file_job_payloads")
        return count


@pytest.fixture
async def worker(session_pool: asyncpg.Pool, tmp_path: Path) -> Worker:
    await run_migrations(session_pool, MIGRATIONS_DIR)
    async with session_pool.acquire() as conn:
        ws = await seed_workspace(conn, name="ws_file")
        await conn.execute(
            "INSERT INTO indexer_configs (workspace_id, provider, model, dimension) "
            "VALUES ($1, 'openai', 'text-embedding-3-small', 1536)",
            ws,
        )
    return Worker(session_pool, ws, RepoStorage(tmp_path))


async def test_file_is_extracted_indexed_and_original_dropped(worker: Worker) -> None:
    job = await worker.process("Note.docx", DOCX, title="Ma note", source_url="https://ex.org/n")
    assert (job["status"], job["files_changed"]) == ("done", 1)
    sent = worker.indexer.indexed[0]
    assert (sent["path"], sent["content"], sent["title"]) == ("Note.docx", "Bonjour\n", "Ma note")
    assert (sent["source_url"], sent["store_source"]) == ("https://ex.org/n", True)
    report = job["extraction"]
    assert (report["status"], report["extractor"], report["extractor_version"]) == (
        "complete",
        "docx",
        "1.0.0",
    )
    assert await worker.payload_count() == 0


async def test_same_text_is_skipped_unless_forced(worker: Worker) -> None:
    await worker.process("a.docx", DOCX)
    # Un ré-enregistrement change les octets du fichier, pas son texte.
    saved_again = make_docx(
        lambda d: (d.add_paragraph("Bonjour"), setattr(d.core_properties, "author", "B"))
    )
    assert saved_again != DOCX
    assert (await worker.process("a.docx", saved_again))["status"] == "skipped"
    assert (await worker.process("a.docx", saved_again, force=True))["status"] == "done"
    assert len(worker.indexer.indexed) == 2


async def test_scanned_pdf_fails_with_ocr_code_and_keeps_existing_index(worker: Worker) -> None:
    await worker.process("a.pdf", make_pdf([pdf_text(LONG)]))
    job = await worker.process("a.pdf", make_pdf([SCANNED]))
    assert (job["status"], job["extraction"]["error"]) == ("error", "ocr_required")
    assert "OCR" in job["error_message"]
    assert (len(worker.indexer.indexed), worker.indexer.deleted) == (1, [])
    assert await worker.payload_count() == 0


async def test_partly_scanned_pdf_is_indexed_and_pages_reported(worker: Worker) -> None:
    job = await worker.process("a.pdf", make_pdf([pdf_text(LONG), SCANNED]))
    assert (job["status"], job["extraction"]["status"]) == ("done", "partial")
    assert job["extraction"]["notices"] == [{"code": "ocr_required", "locations": [2]}]


async def test_image_is_recognised_without_inventing_text(worker: Worker) -> None:
    job = await worker.process("photo.png", make_png())
    assert (job["status"], job["files_changed"]) == ("done", 0)
    assert job["extraction"]["status"] == "no_text"
    assert job["extraction"]["metadata"]["width"] == 40
    assert (worker.indexer.indexed, worker.indexer.deleted) == ([], [])


async def test_image_replacing_a_document_removes_its_stale_text(worker: Worker) -> None:
    await worker.process("a.docx", DOCX, path="doc")
    job = await worker.process("photo.png", make_png(), path="doc")
    assert (job["files_changed"], worker.indexer.deleted) == (1, ["doc"])


async def test_oversized_text_is_refused(worker: Worker, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(job_payloads, "CONTENT_MAX_BYTES", 3)
    job = await worker.process("a.docx", DOCX)
    assert (job["status"], job["extraction"]["error"]) == ("error", "extracted_text_too_large")


async def test_extractor_disabled_after_acceptance_fails_the_job(worker: Worker) -> None:
    job_id = await worker.drop("a.docx", DOCX)
    async with worker.pool.acquire() as conn:
        await set_extractor_enabled(conn, REGISTRY, slug="docx", enabled=False)
    await worker.run()
    job = await worker.job(job_id)
    assert (job["status"], job["extraction"]["error"]) == ("error", "extractor_disabled")


async def test_restart_requeues_file_job_with_its_payload(worker: Worker) -> None:
    job_id = await worker.drop("a.docx", DOCX)
    await worker.pool.execute(
        "UPDATE index_jobs SET status = 'running', started_at = now() WHERE id = $1", job_id
    )
    await reset_stale_running_jobs(worker.pool)
    await worker.run()
    assert (await worker.job(job_id))["status"] == "done"


async def test_extraction_logs_never_contain_document_text(
    worker: Worker, monkeypatch: pytest.MonkeyPatch
) -> None:
    lines: list[str] = []

    def _capture(*args: Any, **kwargs: Any) -> None:
        lines.append(repr((args, kwargs)))

    record: Callable[..., None] = _capture
    monkeypatch.setattr(job_payloads.log, "info", record, raising=False)
    await worker.process("a.docx", DOCX)
    assert any("file_job.extracted" in line and "'docx'" in line for line in lines)
    assert not any("Bonjour" in line for line in lines)
