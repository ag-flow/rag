from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, field_validator
from structlog.testing import capture_logs

from rag.api.errors import InvalidPath, register_error_handlers
from rag.schemas.workspace import PushRequest

_SECRET = "sk-valeur-a-ne-jamais-journaliser"
_PUSH = {"workspace": "w", "path": "a.md", "content": "x"}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")
    algo: str = "ok"

    @field_validator("algo")
    @classmethod
    def _known(cls, v: str) -> str:
        if v != "ok":
            raise ValueError(f"algo inconnu : {v!r}")
        return v


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    register_error_handlers(app)

    @app.post("/push")
    def push(_body: PushRequest) -> None: ...

    @app.post("/strict")
    def strict(_body: _Strict) -> None: ...

    @app.post("/path")
    def path() -> None:
        raise InvalidPath("path_must_be_relative")

    return TestClient(app)


@pytest.mark.parametrize(
    ("url", "body", "status", "reasons"),
    [
        (
            "/push",
            {**_PUSH, "source_url": "/ws/x"},
            422,
            ["body.source_url: source_url_must_be_http"],
        ),
        ("/push", {"workspace": "w", "path": "a.md"}, 422, ["body.content: missing"]),
        (
            "/push",
            {**_PUSH, "content": "a" * (5 * 1024 * 1024 + 1)},
            413,
            ["body.content: content_too_large"],
        ),
        ("/path", {}, 422, ["path: path_must_be_relative"]),
    ],
)
def test_rejection_is_logged_once_with_field_and_reason(
    client: TestClient, url: str, body: dict[str, str], status: int, reasons: list[str]
) -> None:
    with capture_logs() as logs:
        response = client.post(url, json=body)
    assert response.status_code == status
    assert [(e["event"], e["path"], e["status_code"], e["reasons"]) for e in logs] == [
        ("request.rejected", url, status, reasons)
    ]


@pytest.mark.parametrize(
    ("url", "body", "reasons"),
    [
        ("/push", {**_PUSH, "source_url": _SECRET}, ["body.source_url: source_url_must_be_http"]),
        ("/strict", {"algo": _SECRET}, ["body.algo: value_error"]),
        ("/strict", {_SECRET: "x"}, ["body: extra_forbidden"]),
    ],
)
def test_rejection_log_never_contains_received_value(
    client: TestClient, url: str, body: dict[str, str], reasons: list[str]
) -> None:
    with capture_logs() as logs:
        client.post(url, json=body)
    assert logs[0]["reasons"] == reasons
    assert _SECRET not in str(logs)


def test_rejection_log_caps_number_of_reasons(client: TestClient) -> None:
    with capture_logs() as logs:
        client.post("/strict", json={f"k{i}": 1 for i in range(50)})
    assert len(logs[0]["reasons"]) == 10
