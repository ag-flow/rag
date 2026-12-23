from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import asyncpg
import pytest
import pytest_asyncio

from rag.db.migrations import run_migrations
from rag.extraction import errors as err
from rag.extraction.registry import ExtractorRegistry
from rag.schemas.extraction import ExtractionStrategyCreate, ExtractionStrategyPatch
from rag.services.extraction_bindings import set_binding
from rag.services.extraction_catalog import set_extractor_enabled
from rag.services.extraction_routing import load_extraction, resolve_strategy_id
from rag.services.extraction_strategies import create_strategy, patch_strategy
from tests.extraction_samples.slides import SAMPLE_MODULE, SlidesConfig, SlidesExtractor
from tests.integration._workspace_seed import seed_workspace

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"
REGISTRY = ExtractorRegistry({SAMPLE_MODULE: SlidesExtractor()})


@pytest_asyncio.fixture
async def conn(session_pool: asyncpg.Pool) -> AsyncIterator[asyncpg.Connection]:
    await run_migrations(session_pool, MIGRATIONS_DIR)
    async with session_pool.acquire() as connection:
        yield connection


@pytest_asyncio.fixture
async def ws(conn: asyncpg.Connection) -> UUID:
    return await seed_workspace(conn, name="ws_routing")


async def _strategy(
    conn: asyncpg.Connection, scope: UUID | None, label: str, **params: Any
) -> UUID:
    req = ExtractionStrategyCreate(label=label, extractor_slug="slides", params=params)
    return (await create_strategy(conn, REGISTRY, workspace_id=scope, req=req)).id


async def _bind(conn: asyncpg.Connection, scope: UUID | None, strategy: UUID) -> None:
    await set_binding(conn, REGISTRY, workspace_id=scope, extension=".pptx", strategy_id=strategy)


async def test_resolve_priority_explicit_then_workspace_then_global(
    conn: asyncpg.Connection, ws: UUID
) -> None:
    by_default = await _strategy(conn, None, "Défaut")
    by_workspace = await _strategy(conn, ws, "Équipe")
    requested = await _strategy(conn, None, "Demandée")
    await _bind(conn, None, by_default)
    assert await resolve_strategy_id(conn, workspace_id=ws, extension="PPTX") == (
        by_default,
        "global",
    )
    await _bind(conn, ws, by_workspace)
    assert await resolve_strategy_id(conn, workspace_id=ws, extension=".pptx") == (
        by_workspace,
        "workspace",
    )
    assert await resolve_strategy_id(
        conn, workspace_id=ws, extension=".pptx", strategy_slug="extract.demandee"
    ) == (requested, "explicit")


async def test_workspace_strategy_with_same_slug_overrides_params_only_there(
    conn: asyncpg.Connection, ws: UUID
) -> None:
    other = await seed_workspace(conn, name="ws_other", rag_base="rag_other")
    shared = await _strategy(conn, None, "Slides", max_slides=10)
    override = await _strategy(conn, ws, "Slides", max_slides=20)
    await _bind(conn, None, shared)

    resolved, origin = await resolve_strategy_id(conn, workspace_id=ws, extension=".pptx")
    assert (resolved, origin) == (override, "global")
    loaded = await load_extraction(conn, REGISTRY, strategy_id=resolved, extension=".pptx")
    assert loaded.config == SlidesConfig(max_slides=20)
    explicit = await resolve_strategy_id(
        conn, workspace_id=ws, extension=".pptx", strategy_slug="extract.slides"
    )
    assert explicit[0] == override
    assert (await resolve_strategy_id(conn, workspace_id=other, extension=".pptx"))[0] == shared


async def test_resolve_without_binding_raises(conn: asyncpg.Connection, ws: UUID) -> None:
    await _strategy(conn, None, "Non associée")
    with pytest.raises(err.NoExtractionStrategyError):
        await resolve_strategy_id(conn, workspace_id=ws, extension=".odp")


async def test_explicit_strategy_of_another_workspace_is_unknown(
    conn: asyncpg.Connection, ws: UUID
) -> None:
    other = await seed_workspace(conn, name="ws_other", rag_base="rag_other")
    await _bind(conn, None, await _strategy(conn, None, "Défaut"))
    await _strategy(conn, other, "Privée")
    with pytest.raises(err.ExtractionStrategyNotFoundError):
        await resolve_strategy_id(
            conn, workspace_id=ws, extension=".pptx", strategy_slug="extract.privee"
        )


async def test_disabled_workspace_strategy_does_not_fall_back_to_global(
    conn: asyncpg.Connection, ws: UUID
) -> None:
    await _bind(conn, None, await _strategy(conn, None, "Slides"))
    override = await _strategy(conn, ws, "Slides")
    await patch_strategy(
        conn,
        REGISTRY,
        workspace_id=ws,
        strategy_id=override,
        req=ExtractionStrategyPatch(enabled=False),
    )
    resolved, _ = await resolve_strategy_id(conn, workspace_id=ws, extension=".pptx")
    with pytest.raises(err.ExtractionStrategyDisabledError):
        await load_extraction(conn, REGISTRY, strategy_id=resolved, extension=".pptx")


async def test_load_refuses_unusable_extractor(conn: asyncpg.Connection) -> None:
    strategy = await _strategy(conn, None, "Slides")
    with pytest.raises(err.IncompatibleExtractorError):
        await load_extraction(conn, REGISTRY, strategy_id=strategy, extension=".pdf")
    with pytest.raises(err.ExtractorNotInstalledError):
        await load_extraction(conn, ExtractorRegistry({}), strategy_id=strategy, extension=".pptx")
    await set_extractor_enabled(conn, REGISTRY, slug="slides", enabled=False)
    with pytest.raises(err.ExtractorDisabledError):
        await load_extraction(conn, REGISTRY, strategy_id=strategy, extension=".pptx")
    await set_extractor_enabled(conn, REGISTRY, slug="slides", enabled=True)
    loaded = await load_extraction(conn, REGISTRY, strategy_id=strategy, extension=".pptx")
    assert loaded.strategy_slug == "extract.slides"


async def test_load_unknown_strategy_and_stale_params_raise(conn: asyncpg.Connection) -> None:
    with pytest.raises(err.ExtractionStrategyNotFoundError):
        await load_extraction(conn, REGISTRY, strategy_id=uuid4(), extension=".pptx")
    # Paramètres devenus invalides après une évolution du schéma du plugin.
    strategy = await _strategy(conn, None, "Slides")
    await conn.execute(
        "UPDATE extraction_strategies SET params = '{\"obsolete\": 1}' WHERE id = $1", strategy
    )
    with pytest.raises(err.InvalidExtractorParamsError):
        await load_extraction(conn, REGISTRY, strategy_id=strategy, extension=".pptx")
