from __future__ import annotations

import asyncio
import json
import os
from typing import Any

import asyncpg
import pytest
from fastapi.testclient import TestClient

from tests.extraction_samples.files import SCANNED, make_docx, make_pdf, make_png

BASE = "/api/admin/extraction"
DOCX = make_docx(lambda d: d.add_paragraph("Bonjour"))
OTHER_OWNER = "b" * 64


def _execute(sql: str, *args: Any) -> Any:
    async def _run() -> Any:
        conn = await asyncpg.connect(os.environ["DATABASE_URL"])
        try:
            return await conn.fetchval(sql, *args)
        finally:
            await conn.close()

    return asyncio.run(_run())


def _seed_workspace(name: str, owner_id: str | None = None) -> Any:
    return _execute(
        "INSERT INTO workspaces (name, rag_cnx, rag_base, owner_id) "
        "VALUES ($1, 'postgresql://test/c', 'rag_' || $1, $2) RETURNING id",
        name,
        owner_id,
    )


@pytest.fixture
def trial(admin_client: TestClient, admin_headers: dict[str, str]) -> Any:
    def _send(name: str, content: bytes, workspace: str | None = None, **fields: str) -> Any:
        return admin_client.post(
            f"{BASE}/test",
            headers=admin_headers,
            files={"file": (name, content)},
            data=fields,
            params={} if workspace is None else {"workspace": workspace},
        )

    return _send


def test_trial_returns_markdown_and_records_nothing(trial: Any) -> None:
    body = trial("a.docx", DOCX).json()
    assert (body["markdown"], body["truncated"]) == ("Bonjour\n", False)
    assert (body["strategy_slug"], body["strategy_origin"]) == ("extract.docx", "global")
    assert body["report"]["status"] == "complete"
    assert _execute("SELECT count(*) FROM index_jobs") == 0


def test_trial_uses_the_workspace_override(
    trial: Any, admin_client: TestClient, admin_headers: dict[str, str]
) -> None:
    _seed_workspace("ws_trial")
    scope = {"workspace": "ws_trial"}
    own = admin_client.post(
        f"{BASE}/strategies",
        headers=admin_headers,
        params=scope,
        json={"label": "Équipe", "extractor_slug": "docx"},
    ).json()
    admin_client.put(
        f"{BASE}/extensions/.docx",
        headers=admin_headers,
        params=scope,
        json={"strategy_id": own["id"]},
    )
    body = trial("a.docx", DOCX, workspace="ws_trial").json()
    assert (body["strategy_slug"], body["strategy_origin"]) == ("extract.equipe", "workspace")
    explicit = trial("a.docx", DOCX, extractor_strategy="extract.docx").json()
    assert explicit["strategy_origin"] == "explicit"


@pytest.mark.parametrize(
    ("name", "content", "expected"),
    [
        ("a.pdf", make_pdf([SCANNED]), (422, "ocr_required")),
        ("a.docx", make_png(), (415, "file_type_mismatch")),
        ("a.txt", b"x", (415, "no_extraction_strategy")),
    ],
)
def test_trial_error_is_typed(
    trial: Any, name: str, content: bytes, expected: tuple[int, str]
) -> None:
    response = trial(name, content)
    assert (response.status_code, response.json()["detail"]["error"]) == expected


def test_trial_requires_session_and_visible_workspace(trial: Any, admin_client: TestClient) -> None:
    assert admin_client.post(f"{BASE}/test", files={"file": ("a.docx", DOCX)}).status_code == 401
    _seed_workspace("ws_foreign", OTHER_OWNER)
    assert trial("a.docx", DOCX, workspace="ws_foreign").status_code == 404


def _seed_job(workspace_id: Any, path: str, extraction: dict[str, Any]) -> None:
    _execute(
        "INSERT INTO index_jobs (workspace_id, triggered_by, status, path, params) "
        "VALUES ($1, 'file', 'error', $2, $3::jsonb)",
        workspace_id,
        path,
        json.dumps({"extraction": extraction}),
    )


def test_failures_list_only_visible_failed_extractions(
    admin_client: TestClient, admin_headers: dict[str, str]
) -> None:
    failed = {"status": "error", "error": "ocr_required", "message": "OCR requis"}
    mine, other = _seed_workspace("ws_mine"), _seed_workspace("ws_other")
    _seed_job(mine, "scan.pdf", failed)
    _seed_job(mine, "ok.pdf", {"status": "complete"})
    _seed_job(other, "autre.pdf", failed)
    _seed_job(_seed_workspace("ws_foreign", OTHER_OWNER), "secret.pdf", failed)

    rows = admin_client.get(f"{BASE}/failures", headers=admin_headers).json()
    assert {(r["workspace_name"], r["path"], r["error"]) for r in rows} == {
        ("ws_mine", "scan.pdf", "ocr_required"),
        ("ws_other", "autre.pdf", "ocr_required"),
    }
    scoped = admin_client.get(
        f"{BASE}/failures", headers=admin_headers, params={"workspace": "ws_mine"}
    ).json()
    assert [r["path"] for r in scoped] == ["scan.pdf"]


def test_catalog_announces_the_upload_limit(
    admin_client: TestClient, admin_headers: dict[str, str]
) -> None:
    body = admin_client.get(f"{BASE}/extractors", headers=admin_headers).json()
    assert body["upload_max_bytes"] == 25 * 1024 * 1024
    assert {e["slug"] for e in body["extractors"]} == {"docx", "pptx", "pdf", "image"}
