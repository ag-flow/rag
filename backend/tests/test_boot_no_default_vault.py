from __future__ import annotations

from pathlib import Path

import asyncpg
import pytest

from rag.db.migrations import run_migrations
from tests.integration._workspace_seed import seed_workspace

# Le test nécessite Postgres (pg_container fixture)
pytestmark = pytest.mark.asyncio

# Calculé en dehors de toute coroutine (Path.resolve est synchrone — ASYNC240).
_MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"


async def test_boot_workspaces_table_non_empty_and_no_vaults_raises_runtime_error(
    pg_container: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Si workspaces a des rows mais harpocrate_vaults est vide, le lifespan
    doit raise un RuntimeError explicite au boot.
    """
    from rag.main import build_app

    monkeypatch.setenv("DATABASE_URL", pg_container)
    monkeypatch.setenv(
        "RAG_POSTGRES_ADMIN_URL",
        pg_container.rsplit("/", 1)[0] + "/postgres",
    )
    monkeypatch.setenv("RAG_MASTER_KEY", "mk_test_padding_padding_padding_padding")
    monkeypatch.setenv("RAG_PUBLIC_URL", "http://localhost:8000")
    monkeypatch.setenv(
        "HARPOCRATE_DEK",
        "passphrase-of-at-least-32-characters-long",
    )

    app = build_app(version="test", git_sha="testsha", migrations_dir=_MIGRATIONS_DIR)

    # État « workspaces non vide + 0 coffre » ; harpocrate_vaults reste vide.
    async with asyncpg.create_pool(pg_container, min_size=1, max_size=2) as pool:
        await run_migrations(pool, _MIGRATIONS_DIR)
        async with pool.acquire() as conn:
            await seed_workspace(conn, name="test-orphan")

    # Le lifespan doit lever RuntimeError au boot.
    with pytest.raises(RuntimeError, match=r"workspaces|coffre|vault"):
        async with app.router.lifespan_context(app):
            pass  # boot doit échouer
