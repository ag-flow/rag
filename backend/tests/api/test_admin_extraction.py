from __future__ import annotations

import asyncio
import os
from typing import Any
from uuid import uuid4

import asyncpg
import pytest
from fastapi.testclient import TestClient

from rag.extraction.registry import ExtractorRegistry, UnavailableModule
from tests.extraction_samples.slides import SAMPLE_MODULE, SlidesExtractor

BASE = "/api/admin/extraction"
OTHER_OWNER = "a" * 64


def _seed_workspace(name: str, owner_id: str | None = None) -> None:
    async def _run() -> None:
        conn = await asyncpg.connect(os.environ["DATABASE_URL"])
        try:
            await conn.execute(
                "INSERT INTO workspaces (name, rag_cnx, rag_base, owner_id) "
                "VALUES ($1, $2, $3, $4)",
                name,
                "postgresql://test/c",
                f"rag_{name}",
                owner_id,
            )
        finally:
            await conn.close()

    asyncio.run(_run())


class Api:
    def __init__(self, client: TestClient, headers: dict[str, str]) -> None:
        self._client = client
        self._headers = headers

    def call(
        self, method: str, path: str, *, json: Any = None, workspace: str | None = None
    ) -> Any:
        params = {} if workspace is None else {"workspace": workspace}
        return self._client.request(
            method, BASE + path, headers=self._headers, json=json, params=params
        )

    def create(self, label: str, workspace: str | None = None, **body: Any) -> dict[str, Any]:
        payload = {"label": label, "extractor_slug": "slides", **body}
        response = self.call("POST", "/strategies", json=payload, workspace=workspace)
        assert response.status_code == 201, response.text
        created: dict[str, Any] = response.json()
        return created

    def bind(self, extension: str, strategy_id: str, workspace: str | None = None) -> Any:
        return self.call(
            "PUT",
            f"/extensions/{extension}",
            json={"strategy_id": strategy_id},
            workspace=workspace,
        )


def _drop_default_catalog() -> None:
    """Les associations livrées ne sont pas le sujet : chaque test pose les siennes."""

    async def _run() -> None:
        conn = await asyncpg.connect(os.environ["DATABASE_URL"])
        try:
            await conn.execute("DELETE FROM extraction_extension_bindings")
            await conn.execute("DELETE FROM extraction_strategies")
        finally:
            await conn.close()

    asyncio.run(_run())


@pytest.fixture
def extractor(admin_client: TestClient) -> SlidesExtractor:
    _drop_default_catalog()
    plugin = SlidesExtractor()
    admin_client.app.state.extractors = ExtractorRegistry(  # type: ignore[attr-defined]
        {SAMPLE_MODULE: plugin},
        [UnavailableModule(module="rag.extraction.plugins.pdf", reason="ImportError")],
    )
    return plugin


@pytest.fixture
def api(admin_client: TestClient, admin_headers: dict[str, str], extractor: SlidesExtractor) -> Api:
    return Api(admin_client, admin_headers)


@pytest.mark.parametrize("path", ["/extractors", "/strategies", "/extensions"])
def test_routes_require_admin(admin_client: TestClient, path: str) -> None:
    assert admin_client.get(BASE + path).status_code == 401


def test_extractors_expose_manifest_schema_and_unavailable_modules(api: Api) -> None:
    body = api.call("GET", "/extractors").json()
    plugin = body["extractors"][0]
    assert (plugin["slug"], plugin["version"], plugin["extensions"]) == (
        "slides",
        "1.2.0",
        [".odp", ".pptx"],
    )
    assert (plugin["enabled"], plugin["healthy"]) == (True, True)
    assert "max_slides" in plugin["config_schema"]["properties"]
    assert body["unavailable_modules"] == [
        {"module": "rag.extraction.plugins.pdf", "reason": "ImportError"}
    ]


def test_extractor_health_failure_is_visible(api: Api, extractor: SlidesExtractor) -> None:
    extractor.failure = RuntimeError("détail interne")
    response = api.call("GET", "/extractors")
    assert response.json()["extractors"][0]["healthy"] is False
    assert "détail interne" not in response.text


def test_disabling_extractor_is_reflected_on_its_strategies(api: Api) -> None:
    strategy = api.create("Slides")
    assert strategy["extractor_status"] == "available"
    assert api.call("PATCH", "/extractors/slides", json={"enabled": False}).status_code == 200
    assert api.call("GET", "/extractors").json()["extractors"][0]["enabled"] is False
    read = api.call("GET", f"/strategies/{strategy['id']}").json()
    assert read["extractor_status"] == "disabled"
    assert api.call("PATCH", "/extractors/inconnu", json={"enabled": True}).status_code == 404


def test_create_strategy_derives_namespaced_slug_and_conflicts(api: Api) -> None:
    created = api.create("Présentations", params={"max_slides": 5})
    assert (created["slug"], created["scope"]) == ("extract.presentations", "global")
    assert created["params"] == {"max_slides": 5}
    duplicate = api.call(
        "POST", "/strategies", json={"label": "présentations", "extractor_slug": "slides"}
    )
    assert duplicate.status_code == 409


@pytest.mark.parametrize(
    ("body", "expected", "code"),
    [
        ({"params": {"inconnu": 1}}, 422, "invalid_extractor_params"),
        ({"params": {"max_slides": 0}}, 422, "invalid_extractor_params"),
        ({"extractor_slug": "absent"}, 404, "extractor_not_installed"),
        ({"label": "!!!"}, 422, "invalid_extraction_strategy"),
    ],
)
def test_create_strategy_invalid_is_rejected(
    api: Api, body: dict[str, Any], expected: int, code: str
) -> None:
    payload = {"label": "Slides", "extractor_slug": "slides", **body}
    response = api.call("POST", "/strategies", json=payload)
    assert (response.status_code, response.json()["detail"]["error"]) == (expected, code)
    assert api.call("GET", "/strategies").json() == []


def test_patch_strategy_keeps_slug_and_validates_params(api: Api) -> None:
    created = api.create("Slides", params={"max_slides": 5})
    path = f"/strategies/{created['id']}"
    patched = api.call("PATCH", path, json={"label": "Renommée"}).json()
    assert (patched["label"], patched["slug"], patched["params"]) == (
        "Renommée",
        "extract.slides",
        {"max_slides": 5},
    )
    assert api.call("PATCH", path, json={"params": {"max_slides": -1}}).status_code == 422
    assert api.call("GET", path).json()["params"] == {"max_slides": 5}
    assert api.call("PATCH", f"/strategies/{uuid4()}", json={"enabled": False}).status_code == 404


def test_effective_bindings_show_origin_of_each_value(api: Api) -> None:
    _seed_workspace("ws_origin")
    shared = api.create("Slides", params={"max_slides": 10})
    assert api.bind("PPTX", shared["id"]).status_code == 200
    assert api.bind(".odp", shared["id"]).status_code == 200
    override = api.create("Slides", "ws_origin")
    own = api.create("Équipe", "ws_origin")
    assert api.bind(".odp", own["id"], "ws_origin").json()["binding_scope"] == "workspace"

    rows = api.call("GET", "/extensions", workspace="ws_origin").json()
    summary = [
        (r["extension"], r["binding_scope"], r["strategy_id"], r["strategy_scope"]) for r in rows
    ]
    assert summary == [
        (".odp", "workspace", own["id"], "workspace"),
        (".pptx", "global", override["id"], "workspace"),
    ]
    global_rows = api.call("GET", "/extensions").json()
    assert {r["strategy_id"] for r in global_rows} == {shared["id"]}

    assert api.call("DELETE", "/extensions/.odp", workspace="ws_origin").status_code == 204
    assert api.call("DELETE", "/extensions/.odp", workspace="ws_origin").status_code == 404


def test_binding_rebinds_and_refuses_incompatible_or_out_of_scope(api: Api) -> None:
    _seed_workspace("ws_bind")
    first, second = api.create("Un"), api.create("Deux")
    api.bind(".pptx", first["id"])
    assert api.bind(".pptx", second["id"]).json()["strategy_id"] == second["id"]
    assert api.bind(".pdf", first["id"]).json()["detail"]["error"] == "extractor_incompatible"
    assert api.bind("a b", first["id"]).json()["detail"]["error"] == "invalid_extension"
    own = api.create("Privée", "ws_bind")
    assert api.bind(".pptx", own["id"]).status_code == 404


def test_delete_strategy_refused_while_bound(api: Api) -> None:
    strategy = api.create("Slides")
    path = f"/strategies/{strategy['id']}"
    api.bind(".pptx", strategy["id"])
    assert api.call("GET", path).json()["used_by_extensions"] == 1
    refused = api.call("DELETE", path)
    assert (refused.status_code, refused.json()["detail"]["error"]) == (
        409,
        "extraction_strategy_in_use",
    )
    api.call("DELETE", "/extensions/.pptx")
    assert api.call("DELETE", path).status_code == 204
    assert api.call("GET", path).status_code == 404


def test_workspace_scope_cannot_write_global_nor_other_workspace(api: Api) -> None:
    _seed_workspace("ws_one")
    _seed_workspace("ws_two")
    shared, own = api.create("Partagée"), api.create("Privée", "ws_one")
    for strategy_id, workspace in (
        (shared["id"], "ws_one"),
        (own["id"], "ws_two"),
        (own["id"], None),
    ):
        path = f"/strategies/{strategy_id}"
        patch = api.call("PATCH", path, json={"enabled": False}, workspace=workspace)
        assert patch.status_code == 404
        assert api.call("DELETE", path, workspace=workspace).status_code == 404
    assert api.call("GET", f"/strategies/{own['id']}", workspace="ws_two").status_code == 404
    listed = api.call("GET", "/strategies", workspace="ws_two").json()
    assert [s["id"] for s in listed] == [shared["id"]]


def test_workspace_of_another_owner_is_not_found(api: Api) -> None:
    _seed_workspace("ws_foreign", OTHER_OWNER)
    for method, path, body in (
        ("GET", "/strategies", None),
        ("POST", "/strategies", {"label": "X", "extractor_slug": "slides"}),
        ("GET", "/extensions", None),
        ("DELETE", "/extensions/.pptx", None),
    ):
        response = api.call(method, path, json=body, workspace="ws_foreign")
        assert (response.status_code, response.json()["detail"]) == (404, "workspace_not_found")
