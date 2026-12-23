from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient

from rag.main import build_app
from rag.secrets.resolver import SecretResolver

_MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"


@pytest_asyncio.fixture
async def wired_client(
    pg_container: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[TestClient]:
    # monkeypatch.setenv restaure les env vars au teardown — sans ça
    # SYNC_REPOS_ROOT et SYNC_WORKER_POLL_INTERVAL_SECONDS leakent
    # vers tests/unit/test_config.py qui s'appuie sur des defaults vierges.
    monkeypatch.setenv("DATABASE_URL", pg_container)
    monkeypatch.setenv("RAG_POSTGRES_ADMIN_URL", pg_container.rsplit("/", 1)[0] + "/postgres")
    monkeypatch.setenv("RAG_MASTER_KEY", "mk_test_sync_padding_padding_padding_padding")
    monkeypatch.setenv("RAG_PUBLIC_URL", "http://localhost:8000")
    monkeypatch.setenv("ENVIRONMENT", "dev")
    monkeypatch.setenv("SYNC_REPOS_ROOT", str(tmp_path / "repos"))
    monkeypatch.setenv("SYNC_WORKER_POLL_INTERVAL_SECONDS", "1")

    app = build_app(
        version="0.3.0",
        git_sha="testsha",
        resolver_factory=lambda _cfg, _app: SecretResolver(harpocrate_clients={}),
        migrations_dir=_MIGRATIONS_DIR,
    )
    with TestClient(app) as client:
        yield client


def test_sync_worker_attached_to_app_state(wired_client: TestClient) -> None:
    """Après lifespan startup, app.state.sync_worker doit exister."""
    app = wired_client.app
    assert hasattr(app.state, "sync_worker")
    assert app.state.sync_worker is not None


def test_health_responds_after_wireup(wired_client: TestClient) -> None:
    """Le lifespan complet (recovery + worker start) ne casse pas /health."""
    r = wired_client.get("/health")
    assert r.status_code == 200


def test_sync_worker_uses_real_indexer_not_noop(wired_client: TestClient) -> None:
    """Après M4a : l'indexer injecté au SyncWorker doit être RealIndexer."""
    from rag.indexer.real import RealIndexer

    app = wired_client.app
    worker = app.state.sync_worker
    # On accède au `_indexer` privé du worker - pas idéal mais nécessaire
    # pour valider l'injection sans exposer l'attribut publiquement.
    assert isinstance(worker._indexer, RealIndexer), (
        f"Expected RealIndexer, got {type(worker._indexer).__name__}"
    )


def test_sync_worker_slots_follow_admin_env(wired_client: TestClient) -> None:
    """Le plafond de slots de l'IHM (RAG_WORKER_MAX_JOBS, admin.env) doit
    piloter le worker — sans branchement, il retombait sur 1 slot."""
    app = wired_client.app
    assert app.state.sync_worker._max_jobs() == app.state.admin_env.get_worker_max_jobs()


def test_vault_key_change_forgets_resolved_secret_values(wired_client: TestClient) -> None:
    """Une clé de coffre remplacée (Reconnecter, Remplacer la clé) doit vider
    le cache des valeurs résolues : sans branchement, elles survivaient au
    remplacement jusqu'au bout du TTL — y compris vers un autre wallet."""
    from rag.secrets.resolver import _CacheEntry

    app = wired_client.app
    resolver = app.state.resolver
    resolver._cache["${vault://k:chemin}"] = _CacheEntry(value="v", expires_at=1e12)
    app.state.harpocrate_vaults_service._invalidate_caches()
    assert resolver._cache == {}


def test_sync_worker_receives_file_extraction(wired_client: TestClient) -> None:
    """Sans ce branchement, tout fichier accepté échouerait dans le worker."""
    app = wired_client.app
    extraction = app.state.sync_worker._file_extraction
    assert extraction.registry is app.state.extractors
    assert extraction.limits.timeout_seconds == 120
    assert extraction.limits.memory_bytes == 1024 * 1024 * 1024
