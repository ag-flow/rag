from __future__ import annotations

import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import structlog
from fastapi import FastAPI
from starlette.middleware.sessions import SessionMiddleware

from rag.admin_env import AdminEnvStore
from rag.api.admin import build_admin_router
from rag.api.admin.circuit_breaker import build_circuit_breaker_router
from rag.api.admin_auth_config import build_admin_auth_config_router
from rag.api.admin_chunking_preview import build_chunking_preview_router
from rag.api.admin_chunking_strategies import build_chunking_strategies_router
from rag.api.admin_endpoint_sharing import router as admin_endpoint_sharing_router
from rag.api.admin_events_producer import build_events_producer_router
from rag.api.admin_extraction import router as admin_extraction_router
from rag.api.admin_files import router as admin_files_router
from rag.api.admin_git_credentials import router as admin_git_credentials_router
from rag.api.admin_git_credentials import router_global as admin_git_creds_global_router
from rag.api.admin_harpocrate_connect import router as admin_harpocrate_connect_router
from rag.api.admin_harpocrate_vaults import router as admin_harpocrate_vaults_router
from rag.api.admin_index_keys import build_index_keys_router
from rag.api.admin_load_gate import build_admin_load_gate_router
from rag.api.admin_oidc import build_admin_oidc_router
from rag.api.admin_processing import build_admin_processing_router
from rag.api.admin_provider_keys import router as admin_provider_keys_router
from rag.api.admin_provider_keys import router_global as admin_provider_keys_global_router
from rag.api.admin_search_test import router as admin_search_test_router
from rag.api.admin_ssh_keys import router as admin_ssh_keys_router
from rag.api.admin_ssh_keys import router_global as admin_ssh_keys_global_router
from rag.api.admin_users import router as admin_users_router
from rag.api.admin_vault_endpoints import router as admin_vault_endpoints_router
from rag.api.admin_webhooks import build_webhooks_router
from rag.api.auth import build_auth_router
from rag.api.auth_methods import build_auth_methods_router
from rag.api.contracts import build_contracts_router
from rag.api.enrichments import router_languages as enrichment_languages_router
from rag.api.enrichments import router_prompts as enrichment_prompts_router
from rag.api.enrichments import router_triggers as enrichment_triggers_router
from rag.api.errors import register_error_handlers
from rag.api.git_webhooks import build_git_webhooks_router
from rag.api.health import build_health_router
from rag.api.ingestion_journal import IngestionJournalMiddleware
from rag.api.library_apikey import build_library_apikey_router
from rag.api.mcp import build_mcp_router
from rag.api.mcp_standard import (
    McpPathNormalizerMiddleware,
    RagMcpDispatcher,
    build_mcp_asgi,
    mcp_session_lifespan,
)
from rag.api.me_api_keys import build_me_api_keys_router
from rag.api.me_profile import build_me_profile_router
from rag.api.oauth_metadata import router as oauth_metadata_router
from rag.api.openapi_security import install_openapi_security
from rag.api.playground import router_admin as playground_admin_router
from rag.api.playground import router_chat as playground_chat_router
from rag.api.playground_search import router_search as playground_search_router
from rag.api.setup import build_setup_router
from rag.api.workspace import build_workspace_router
from rag.api.workspace_lifecycle import build_workspace_lifecycle_router
from rag.api.workspace_query import build_workspace_query_router
from rag.api.ws import router as ws_router
from rag.config import Settings
from rag.db.migrations import run_migrations
from rag.db.pool import WorkspacePoolRegistry
from rag.db.workspace_migrations import apply_pending_for_all_workspaces
from rag.extraction.registry import load_registry
from rag.extraction.runner import FileExtraction
from rag.extraction.sandbox import ExtractionLimits
from rag.logging_setup import setup_logging
from rag.secrets.client_provider import HarpocrateClientProvider
from rag.secrets.resolver import SecretResolver
from rag.services.harpocrate_connect import HarpocrateConnectService
from rag.services.harpocrate_vaults import HarpocrateVaultsService
from rag.services.local_auth import LocalAuthService
from rag.services.oidc import OidcService

log = structlog.get_logger(__name__)

ResolverFactory = Callable[[Settings, FastAPI], SecretResolver]


def _default_resolver_factory(settings: Settings, app: FastAPI) -> SecretResolver:
    """Factory par défaut : retourne un `SecretResolver` qui consomme le
    `HarpocrateClientProvider` posé sur `app.state.client_provider` par le
    lifespan (cf. `_build_client_provider`).

    Les factories stub (tests) peuvent retourner un resolver arbitraire
    bâti sur `harpocrate_clients={}` ; le `client_provider` reste branché
    en `app.state` et continue à servir les sites qui en ont besoin
    (routers, worker, OidcService).
    """
    return SecretResolver(client_provider=app.state.client_provider)


def _build_client_provider(settings: Settings, app: FastAPI) -> HarpocrateClientProvider:
    """Construit le `HarpocrateClientProvider` (DB-first + fallback env) et
    binde le `HarpocrateVaultsService` pour propager les invalidations cache.

    Prérequis : `app.state.pools` et `app.state.harpocrate_vaults_service`
    doivent déjà être initialisés.
    """
    vaults_service: HarpocrateVaultsService = app.state.harpocrate_vaults_service
    client_provider = HarpocrateClientProvider(
        settings=settings,
        vaults_service=vaults_service,
        db_pool=app.state.pools.config_pool,
    )
    vaults_service.bind_client_provider(client_provider)
    return client_provider


def _default_migrations_dir() -> Path:
    """Dossier des migrations SQL — résolu relativement à ce fichier."""
    return Path(__file__).resolve().parents[2] / "migrations"


def build_app(
    *,
    version: str = "0.1.0",
    git_sha: str | None = None,
    resolver_factory: ResolverFactory = _default_resolver_factory,
    migrations_dir: Path | None = None,
) -> FastAPI:
    """Factory FastAPI — paramètres injectables pour les tests.

    Le lifespan :
    1. ouvre les pools `config` + `admin` via `WorkspacePoolRegistry.start()`,
    2. applique les migrations SQL sur `rag_config`,
    3. construit le `SecretResolver` et l'attache à `app.state.resolver`,
    4. expose la `master_key` sur `app.state.master_key` (consommée par
       `require_master_key`),
    5. ferme proprement tous les pools à l'arrêt.
    """
    settings = Settings()  # type: ignore[call-arg]
    setup_logging(settings.log_level, settings.environment)

    _mcp_dispatcher = RagMcpDispatcher(build_mcp_asgi())

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        log.info("app.lifespan.start", environment=settings.environment)

        app.state.master_key = settings.rag_master_key.get_secret_value()
        app.state.settings = settings
        app.state.version = version
        app.state.git_sha = git_sha or os.environ.get("GIT_SHA", "unknown")
        app.state.environment = settings.environment
        app.state.extractors = load_registry()
        app.state.file_extraction = FileExtraction(
            registry=app.state.extractors,
            limits=ExtractionLimits(
                timeout_seconds=settings.rag_extraction_timeout_seconds,
                memory_bytes=settings.rag_extraction_memory_mb * 1024 * 1024,
            ),
        )
        app.state.upload_max_bytes = settings.rag_upload_max_mb * 1024 * 1024

        registry = WorkspacePoolRegistry(
            config_dsn=str(settings.database_url),
            admin_dsn=str(settings.rag_postgres_admin_url),
        )
        sync_worker = None
        events_worker = None
        try:
            await registry.start()
            app.state.pools = registry
            app.state.admin_dsn = str(settings.rag_postgres_admin_url)

            target_dir = migrations_dir or _default_migrations_dir()
            await run_migrations(registry.config_pool, target_dir)

            # Boot guard : si des workspaces existent en BDD, au moins un coffre
            # Harpocrate doit être configuré (sinon impossible de résoudre les
            # api_key_ref — service incohérent dès la première requête MCP).
            async with registry.config_pool.acquire() as conn:
                workspaces_count = await conn.fetchval("SELECT COUNT(*) FROM workspaces")
                vault_count = await conn.fetchval("SELECT COUNT(*) FROM harpocrate_vaults")
            if workspaces_count > 0 and vault_count == 0:
                raise RuntimeError(
                    f"Incohérence : {workspaces_count} workspace(s) présent(s) mais "
                    "aucun coffre Harpocrate configuré. Recréer un coffre via "
                    "/ui/settings/harpocrate-vaults ou supprimer les workspaces."
                )

            # M9-T9 : boot scan — applique les migrations workspace manquantes sur
            # toutes les bases référencées dans la table `workspaces`. Fail-fast :
            # si une base est inaccessible ou si une migration plante, le lifespan
            # remonte l'exception et le service refuse de démarrer. Les logs
            # indiquent quel workspace a échoué (cf. apply_pending_for_all_workspaces).
            await apply_pending_for_all_workspaces(registry.config_pool)

            # Le service Harpocrate est créé ici (et non dans la factory) pour que
            # les tests qui injectent un `resolver_factory` stub bénéficient quand
            # même du service + du seed env (rétrocompat).
            app.state.harpocrate_vaults_service = HarpocrateVaultsService(settings)
            app.state.harpocrate_connect_service = HarpocrateConnectService(
                settings, app.state.harpocrate_vaults_service
            )

            # Le `HarpocrateClientProvider` est branché en `app.state` AVANT le
            # resolver_factory pour que tous les sites (routers, worker, OidcService)
            # puissent appeler `await app.state.client_provider.get_default_vault_name()`,
            # même quand un test injecte un `resolver_factory` stub.
            app.state.client_provider = _build_client_provider(settings, app)

            # La factory par défaut retourne un `SecretResolver` qui consomme
            # `app.state.client_provider`. Les factories stub (tests) peuvent
            # retourner un resolver arbitraire ; `client_provider` reste attaché
            # à `app.state` indépendamment.
            app.state.resolver = resolver_factory(settings, app)
            # Les résolveurs stub des tests n'ont pas de cache à invalider.
            if isinstance(app.state.resolver, SecretResolver):
                app.state.harpocrate_vaults_service.bind_resolved_values_cache(app.state.resolver)

            app.state.admin_env = AdminEnvStore(settings.rag_admin_env_file)
            from rag.services.load_gate import LoadGate

            app.state.load_gate = LoadGate(
                app.state.admin_env, proc_root=settings.rag_load_gate_proc_root
            )
            app.state.oidc = OidcService(
                config_pool=registry.config_pool,
                public_url=str(settings.rag_public_url).rstrip("/"),
                client_secret_provider=app.state.admin_env.get_oidc_client_secret,
            )
            app.state.public_url = str(settings.rag_public_url).rstrip("/")

            app.state.local_auth = LocalAuthService(
                pool=registry.config_pool,
                ttl_seconds=settings.rag_local_session_ttl_seconds,
            )

            # M3 : recovery au boot (jobs running orphelins → error)
            from rag.sync.recovery import reset_stale_running_jobs

            await reset_stale_running_jobs(registry.config_pool)

            # M4a : démarre le sync worker avec RealIndexer (remplace NoOpIndexer)
            # M4b : indexer aussi exposé sur app.state pour le router push synchrone
            from rag.indexer.real import RealIndexer
            from rag.services.job_log_bus import JobLogBus
            from rag.sync.repo_storage import RepoStorage
            from rag.sync.worker import SyncWorker

            indexer = RealIndexer(
                config_pool=registry.config_pool,
                pool_registry=registry,
                secret_resolver=app.state.resolver,
                client_provider=app.state.client_provider,
            )
            app.state.indexer = indexer
            app.state.job_log_bus = JobLogBus()
            _mcp_dispatcher.set_app_state(app.state)

            webhook_secret: str | None = (
                settings.rag_webhook_secret.get_secret_value()
                if settings.rag_webhook_secret
                else None
            )
            sync_worker = SyncWorker(
                config_pool=registry.config_pool,
                storage=RepoStorage(root=settings.sync_repos_root),
                indexer=indexer,
                resolver=app.state.resolver,
                client_provider=app.state.client_provider,
                poll_interval_seconds=settings.sync_worker_poll_interval_seconds,
                default_sync_interval_seconds=settings.sync_default_interval_seconds,
                job_log_bus=app.state.job_log_bus,
                webhook_secret=webhook_secret,
                load_gate=app.state.load_gate,
                max_jobs_provider=app.state.admin_env.get_worker_max_jobs,
                file_extraction=app.state.file_extraction,
            )
            await sync_worker.start()
            app.state.sync_worker = sync_worker

            # Worker du producteur d'events vers workflow (outbox → POST signé).
            from rag.events.worker import WorkflowEventsWorker

            events_worker = WorkflowEventsWorker(
                config_pool=registry.config_pool,
                resolver=app.state.resolver,
            )
            await events_worker.start()
            app.state.events_worker = events_worker
        except BaseException:
            log.error("app.lifespan.startup_failed", exc_info=True)
            if events_worker is not None:
                await events_worker.stop()
            if sync_worker is not None:
                await sync_worker.stop()
            await registry.close_all()
            raise

        log.info("app.lifespan.ready")
        # Démarre le task group du serveur MCP streamable monté sur /mcp
        # (non géré par FastAPI pour une sous-app montée).
        async with mcp_session_lifespan():
            try:
                yield
            finally:
                log.info("app.lifespan.shutdown")
                if hasattr(app.state, "events_worker"):
                    await app.state.events_worker.stop()
                if hasattr(app.state, "sync_worker"):
                    await app.state.sync_worker.stop()
                await registry.close_all()

    app = FastAPI(
        title="ag-flow.rag",
        version=version,
        description=(
            "Service d'infrastructure RAG — indexation de corpus git, recherche "
            "hybride (vectorielle + lexicale) et outils MCP pour agents.\n\n"
            "Contrats publics : index [/api/contracts](/api/contracts) — OpenAPI "
            "(ce document) pour le REST, schéma des outils MCP sur "
            "[/api/contracts/mcp-tools](/api/contracts/mcp-tools)."
        ),
        # `servers` : URL publique de base pour les consommateurs du contrat
        # OpenAPI (sans elle, un importeur ne sait pas où appeler).
        servers=[{"url": str(settings.rag_public_url).rstrip("/")}],
        lifespan=lifespan,
    )
    # Le connecteur MCP est monté sur `/mcp` : une requête sur `/mcp` (sans slash)
    # serait redirigée en 307 vers `/mcp/`, que les clients MCP streamable (anyio)
    # ne suivent PAS sur le POST d'initialisation → « backend injoignable /
    # TaskGroup ». Ce middleware ASGI pur réécrit `/mcp` → `/mcp/` AVANT le
    # routage (pas de redirect HTTP, streaming préservé).
    app.add_middleware(McpPathNormalizerMiddleware)
    app.add_middleware(IngestionJournalMiddleware)
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.rag_session_secret.get_secret_value(),
        same_site="lax",
        https_only=(settings.environment != "dev"),
    )
    app.include_router(build_health_router())
    app.include_router(build_contracts_router())
    app.include_router(build_admin_router(), prefix="/api/admin")
    app.include_router(build_admin_oidc_router(), prefix="/api/admin")
    app.include_router(build_admin_auth_config_router(), prefix="/api/admin")
    app.include_router(build_admin_load_gate_router(), prefix="/api/admin")
    app.include_router(build_admin_processing_router(), prefix="/api/admin")
    app.include_router(admin_search_test_router)
    # Avant le routeur des coffres : ses routes `/{vault_id}/…` ne doivent pas
    # capter `/connect/…`.
    app.include_router(admin_users_router)
    app.include_router(admin_harpocrate_connect_router)
    app.include_router(admin_harpocrate_vaults_router)
    app.include_router(admin_vault_endpoints_router)
    app.include_router(admin_endpoint_sharing_router)
    app.include_router(admin_provider_keys_router)
    app.include_router(admin_provider_keys_global_router)
    app.include_router(admin_git_credentials_router)
    app.include_router(admin_git_creds_global_router)
    app.include_router(admin_ssh_keys_router)
    app.include_router(admin_ssh_keys_global_router)
    app.include_router(build_index_keys_router(), prefix="/api/admin")
    app.include_router(build_circuit_breaker_router(), prefix="/api/admin")
    app.include_router(build_webhooks_router(), prefix="/api/admin")
    app.include_router(build_events_producer_router())
    app.include_router(build_chunking_strategies_router())
    app.include_router(build_chunking_preview_router())
    app.include_router(admin_extraction_router)
    app.include_router(admin_files_router)
    app.include_router(build_auth_router())
    app.include_router(build_auth_methods_router())
    app.include_router(build_me_api_keys_router())
    app.include_router(build_me_profile_router())
    app.include_router(build_setup_router())
    # Préfixe /api/v1 : ces endpoints Bearer doivent être sous un chemin routé par
    # le reverse-proxy vers le backend (comme /api/v1/search). À la racine, Caddy
    # ne les proxifie pas et sert une réponse par défaut.
    app.include_router(build_workspace_router(), prefix="/api/v1")
    app.include_router(build_workspace_lifecycle_router(), prefix="/api/v1")
    app.include_router(build_workspace_query_router(), prefix="/api/v1")
    app.include_router(build_library_apikey_router())
    app.include_router(build_mcp_router())
    app.include_router(oauth_metadata_router)
    app.mount("/mcp", _mcp_dispatcher)
    app.include_router(build_git_webhooks_router())
    app.include_router(ws_router)
    app.include_router(playground_admin_router)
    app.include_router(playground_chat_router)
    app.include_router(playground_search_router)
    app.include_router(enrichment_languages_router)
    app.include_router(enrichment_prompts_router)
    app.include_router(enrichment_triggers_router)
    register_error_handlers(app)
    install_openapi_security(app)
    return app


# Pas de `app` module-level — le Dockerfile invoque uvicorn avec `--factory`
# sur `rag.main:build_app`, ce qui appelle la factory au démarrage du serveur
# et laisse une éventuelle ValidationError (env var manquante) remonter
# proprement. L'alternative `try/except + app=None` masquait les vraies erreurs
# de configuration au runtime (NoneType is not callable peu lisible).
# En tests, on importe `build_app` directement et la fixture pose les env
# avant l'appel.
