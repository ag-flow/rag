from __future__ import annotations

import asyncio
import os
from collections.abc import Iterator
from typing import Any

import asyncpg
import pytest
from fastapi.testclient import TestClient

from tests.api._helpers import make_ws_with_user_key
from tests.extraction_samples.files import make_docx, make_png

URL = "/api/v1/index/file"
DOCX = make_docx(lambda d: d.add_paragraph("Bonjour"))
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
OTHER_OWNER = "b" * 64


def _query(sql: str, *args: Any) -> list[dict[str, Any]]:
    async def _run() -> list[dict[str, Any]]:
        conn = await asyncpg.connect(os.environ["DATABASE_URL"])
        try:
            return [dict(row) for row in await conn.fetch(sql, *args)]
        finally:
            await conn.close()

    return asyncio.run(_run())


class Uploader:
    def __init__(self, client: TestClient, admin_headers: dict[str, str]) -> None:
        self.client = client
        self._admin = admin_headers
        _, key = make_ws_with_user_key(client, admin_headers, "ws_up")
        self.headers = {"Authorization": f"Bearer {key}"}

    def send(
        self,
        name: str = "Note.docx",
        content: bytes = DOCX,
        mime: str = "application/octet-stream",
        **fields: str,
    ) -> Any:
        return self.client.post(
            URL,
            headers=self.headers,
            files={"file": (name, content, mime)},
            data={"workspace": "ws_up", **fields},
        )

    def send_admin(self, workspace: str, headers: dict[str, str] | None = None) -> Any:
        return self.client.post(
            f"/api/admin/workspaces/{workspace}/files",
            headers=self._admin if headers is None else headers,
            files={"file": ("Note.docx", DOCX, DOCX_MIME)},
        )


@pytest.fixture
def uploader(
    admin_client: TestClient, admin_headers: dict[str, str], cleanup_ws_dbs_api: None
) -> Iterator[Uploader]:
    yield Uploader(admin_client, admin_headers)


def _error(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["detail"]["error"]


def test_file_is_queued_with_both_strategies_bound(uploader: Uploader) -> None:
    response = uploader.send(
        mime=DOCX_MIME, path="dir/n.docx", title="Titre", extractor_strategy="extract.docx"
    )
    assert response.status_code == 202, response.text
    assert response.json()["status"] == "pending"
    assert response.headers["X-Correlation-ID"]
    row = _query(
        "SELECT p.*, j.triggered_by, j.params, s.slug FROM file_job_payloads p "
        "JOIN index_jobs j ON j.id = p.job_id "
        "JOIN extraction_strategies s ON s.id = p.extraction_strategy_id"
    )[0]
    assert (row["path"], row["file_name"], row["extension"]) == ("dir/n.docx", "Note.docx", ".docx")
    assert (row["content"], row["title"], row["slug"]) == (DOCX, "Titre", "extract.docx")
    assert (row["triggered_by"], row["chunking_strategy_id"]) == ("file", None)
    listed = uploader.client.get(
        f"/api/v1/jobs/{row['job_id']}", headers=uploader.headers, params={"workspace": "ws_up"}
    )
    assert (listed.status_code, listed.json()["status"]) == (200, "pending")


def test_path_defaults_to_base_name_of_a_windows_path(uploader: Uploader) -> None:
    assert uploader.send(name="C:\\Bureau\\Note.DOCX").status_code == 202
    row = _query("SELECT path, extension FROM file_job_payloads")[0]
    assert (row["path"], row["extension"]) == ("Note.DOCX", ".docx")


@pytest.mark.parametrize(
    ("upload", "expected"),
    [
        ({"name": "a.exe", "content": b"MZ"}, (415, "no_extraction_strategy")),
        ({"name": "sans-extension"}, (415, "invalid_extension")),
        ({"content": make_png()}, (415, "file_type_mismatch")),
        ({"mime": "application/pdf"}, (415, "file_type_mismatch")),
        ({"extractor_strategy": "extract.pdf"}, (415, "extractor_incompatible")),
        ({"content": b""}, (422, "file_empty")),
        ({"content": DOCX[:300]}, (422, "file_invalid")),
        ({"extractor_strategy": "extract.absente"}, (422, "extraction_strategy_not_found")),
        ({"chunking_strategy": "absente"}, (422, "unknown_chunking_strategy")),
    ],
)
def test_refusal_is_typed_and_leaves_no_job(
    uploader: Uploader, upload: dict[str, Any], expected: tuple[int, str]
) -> None:
    assert _error(uploader.send(**upload)) == expected
    assert _query("SELECT 1 FROM index_jobs") == []


@pytest.mark.parametrize(
    "fields",
    [
        {"path": "../x"},
        {"source_url": "javascript:x"},
        {"inconnu": "1"},
        {"force": "?"},
        {"title": "a\x00b"},
    ],
)
def test_invalid_field_is_refused(uploader: Uploader, fields: dict[str, str]) -> None:
    assert uploader.send(**fields).status_code == 422
    assert _query("SELECT 1 FROM index_jobs") == []


def test_missing_file_is_refused(uploader: Uploader) -> None:
    response = uploader.client.post(URL, headers=uploader.headers, data={"workspace": "ws_up"})
    assert _error(response) == (422, "file_missing")


def test_oversized_file_is_refused_with_and_without_content_length(uploader: Uploader) -> None:
    uploader.client.app.state.upload_max_bytes = 1000  # type: ignore[attr-defined]
    assert _error(uploader.send(content=b"x" * 1001)) == (413, "file_too_large")
    assert _error(uploader.send(content=b"x" * 200_000)) == (413, "file_too_large")

    def _chunks() -> Iterator[bytes]:
        yield b'--b\r\nContent-Disposition: form-data; name="file"; filename="a.docx"\r\n\r\n'
        for _ in range(200):
            yield b"x" * 10_000

    response = uploader.client.post(
        URL,
        headers={**uploader.headers, "Content-Type": "multipart/form-data; boundary=b"},
        content=_chunks(),
    )
    assert _error(response) == (413, "file_too_large")


def test_authentication_precedes_reading_the_body(uploader: Uploader) -> None:
    uploader.client.app.state.upload_max_bytes = 10  # type: ignore[attr-defined]
    uploader.headers = {"Authorization": "Bearer inconnue"}
    # Un 413 prouverait que le corps a été examiné avant la clé.
    assert uploader.send(content=b"x" * 200_000).status_code == 401


def test_read_only_key_cannot_upload(
    uploader: Uploader, admin_client: TestClient, admin_headers: dict[str, str]
) -> None:
    key = admin_client.post(
        "/api/me/api-keys", headers=admin_headers, json={"name": "lecture", "scope": "read"}
    ).json()["api_key"]
    uploader.headers = {"Authorization": f"Bearer {key}"}
    assert uploader.send().status_code in (401, 403)
    assert _query("SELECT 1 FROM index_jobs") == []


def test_rejection_is_journaled_with_its_target(uploader: Uploader) -> None:
    uploader.send(name="a.exe", content=b"MZ", path="dir/a.exe")
    row = _query("SELECT workspace, doc_path, http_status, reason FROM ingestion_rejections")[0]
    assert (row["workspace"], row["doc_path"], row["http_status"]) == ("ws_up", "dir/a.exe", 415)
    assert ".exe" in row["reason"]


def test_admin_upload_uses_the_same_pipeline(uploader: Uploader) -> None:
    assert uploader.send_admin("ws_up").status_code == 202
    assert _query("SELECT path FROM file_job_payloads") == [{"path": "Note.docx"}]


def test_admin_upload_requires_session_and_ownership(uploader: Uploader) -> None:
    assert uploader.send_admin("ws_up", headers={}).status_code == 401
    _query("UPDATE workspaces SET owner_id = $1", OTHER_OWNER)
    assert uploader.send_admin("ws_up").status_code == 404
    assert _query("SELECT 1 FROM index_jobs") == []


def test_openapi_declares_the_multipart_body(uploader: Uploader) -> None:
    spec = uploader.client.get("/api/contracts/openapi-apikey").json()
    operation = spec["paths"][URL]["post"]
    schema = operation["requestBody"]["content"]["multipart/form-data"]["schema"]
    assert set(schema["required"]) == {"file", "workspace"}
    assert {"path", "extractor_strategy", "chunking_strategy", "force"} <= set(schema["properties"])
    assert {"202", "413", "415", "422"} <= set(operation["responses"])
