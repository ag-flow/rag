from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol

import asyncpg
import structlog

from rag.extraction.runner import FileExtraction
from rag.indexer.protocol import IndexerProtocol
from rag.schemas.sync import JobToProcess
from rag.services.job_log_bus import JobLogBus
from rag.services.load_gate import LoadGate
from rag.sync.executor import execute_picked_job, pick_next_pending_job
from rag.sync.repo_storage import RepoStorage
from rag.sync.scheduler import schedule_due_sources

log = structlog.get_logger(__name__)

# Rappel périodique tant que le gate de charge bloque le pick : une pause qui
# dure ne doit pas se résumer à une seule ligne de log noyée dans l'historique.
PAUSE_REMINDER_SECONDS = 600


def _utcnow() -> datetime:
    return datetime.now(UTC)


class _ResolverProtocol(Protocol):
    async def resolve_with_retry(self, ref: str) -> str: ...


class _ClientProviderProtocol(Protocol):
    async def get_default_vault_name(self) -> str | None: ...


class SyncWorker:
    """Worker asyncio géré par le lifespan FastAPI.

    Boucle infinie qui réveille toutes les `poll_interval_seconds` :
      1. schedule_due_sources(...) → INSERT jobs pour les sources dues
      2. remplissage des slots : pick séquentiel (équité par owner, un job
         par workspace — voir pick_next_pending_job) puis exécution en tasks
         asyncio concurrentes, jusqu'à `max_jobs_provider()` jobs en vol
      3. attente du cycle suivant — chaque fin de job re-remplit son slot
         aussitôt, sinon la file avancerait d'un job par slot et par cycle

    Parallélisme (feature a9719d13) : N slots globaux dans CE process — les
    picks restent séquentiels dans la boucle (l'ordonnancement équitable lit
    les jobs `running` committés), seule l'exécution est concurrente. Le
    circuit breaker et le throttling par endpoint sont in-process : ils
    restent cohérents tant que le worker vit dans le process de l'app.

    Lifecycle :
      - `await worker.start()` lance la task.
      - `await worker.stop()` set un Event d'arrêt et await la task (avec
        timeout pour éviter les hang). Idempotent.

    Single replica : la sub-query `NOT EXISTS pending|running` du scheduler
    + `FOR UPDATE SKIP LOCKED` du picker rendent multi-worker safe en théorie,
    mais l'exclusion par workspace/owner n'est garantie qu'avec des picks
    sérialisés — un seul process worker.
    """

    def __init__(
        self,
        *,
        config_pool: asyncpg.Pool,
        storage: RepoStorage,
        indexer: IndexerProtocol,
        resolver: _ResolverProtocol,
        client_provider: _ClientProviderProtocol,
        poll_interval_seconds: int,
        default_sync_interval_seconds: int,
        job_log_bus: JobLogBus | None = None,
        webhook_secret: str | None = None,
        load_gate: LoadGate | None = None,
        max_jobs_provider: Callable[[], int] | None = None,
        clock: Callable[[], datetime] = _utcnow,
        file_extraction: FileExtraction | None = None,
    ) -> None:
        self._config_pool = config_pool
        self._storage = storage
        self._indexer = indexer
        self._resolver = resolver
        self._client_provider = client_provider
        self._poll_interval = poll_interval_seconds
        self._default_sync_interval = default_sync_interval_seconds
        self._job_log_bus = job_log_bus
        self._webhook_secret = webhook_secret
        self._load_gate = load_gate
        self._max_jobs_provider = max_jobs_provider
        self._clock = clock
        self._file_extraction = file_extraction
        self._gate_paused_since: datetime | None = None
        self._last_pause_log: datetime | None = None
        self._job_tasks: set[asyncio.Task[None]] = set()
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        # Signale une fin de job (slot libre) ou une demande d'arrêt.
        self._wake_event = asyncio.Event()

    async def start(self) -> None:
        """Démarre la task de fond. No-op si déjà démarrée."""
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._wake_event.clear()
        self._task = asyncio.create_task(self._run(), name="sync-worker")
        log.info("sync.worker.started", poll_interval=self._poll_interval)

    async def stop(self, *, stop_timeout: float = 10.0) -> None:
        """Demande l'arrêt et attend la task + les jobs en vol. Idempotent."""
        self._stop_event.set()
        self._wake_event.set()
        if self._task is None:
            return
        pending = {self._task, *self._job_tasks}
        try:
            await asyncio.wait_for(
                asyncio.gather(*pending, return_exceptions=True),
                timeout=stop_timeout,
            )
        except TimeoutError:
            log.warning("sync.worker.stop_timeout")
            for task in pending:
                task.cancel()
        finally:
            self._task = None
            self._job_tasks.clear()
            log.info("sync.worker.stopped")

    @property
    def active_jobs(self) -> int:
        """Jobs en cours d'exécution dans ce process (slots occupés)."""
        return sum(1 for t in self._job_tasks if not t.done())

    def _max_jobs(self) -> int:
        """Plafond de slots, relu à chaud (admin.env). Borné à 1 minimum."""
        if self._max_jobs_provider is None:
            return 1
        try:
            return max(1, int(self._max_jobs_provider()))
        except Exception:
            log.warning("sync.worker.max_jobs_provider_failed")
            return 1

    @property
    def gate_paused_since(self) -> datetime | None:
        """Début de la pause courante imposée par le gate de charge (UTC), None
        si le worker picke normalement."""
        return self._gate_paused_since

    def _gate_allows_pickup(self) -> bool:
        """Gate de charge serveur (enabler 01f8992b) : surchargé ⇒ on saute le
        pick de job de ce cycle, la file DB fait le backpressure. Log aux
        transitions (pause/reprise) et rappel toutes les
        `PAUSE_REMINDER_SECONDS` tant que la pause dure."""
        if self._load_gate is None:
            return True
        status = self._load_gate.status()
        now = self._clock()
        if status.overloaded:
            self._log_pause(now, status.reasons)
        elif self._gate_paused_since is not None:
            paused_for = (now - self._gate_paused_since).total_seconds()
            log.info("sync.worker.load_gate_resumed", paused_for_seconds=int(paused_for))
            self._gate_paused_since = None
            self._last_pause_log = None
        return not status.overloaded

    def _log_pause(self, now: datetime, reasons: list[str]) -> None:
        if self._gate_paused_since is None:
            self._gate_paused_since = now
            self._last_pause_log = now
            log.warning("sync.worker.load_gate_paused", reasons=reasons)
            return
        last = self._last_pause_log or self._gate_paused_since
        if (now - last).total_seconds() < PAUSE_REMINDER_SECONDS:
            return
        self._last_pause_log = now
        log.warning(
            "sync.worker.load_gate_still_paused",
            reasons=reasons,
            paused_since=self._gate_paused_since.isoformat(),
            paused_for_seconds=int((now - self._gate_paused_since).total_seconds()),
        )

    async def _run_job(self, job: JobToProcess) -> None:
        """Exécute un job pické dans sa task dédiée — jamais d'exception qui
        remonte (l'échec d'un job ne doit pas toucher les autres slots)."""
        try:
            await execute_picked_job(
                job=job,
                config_pool=self._config_pool,
                storage=self._storage,
                indexer=self._indexer,
                resolver=self._resolver,
                client_provider=self._client_provider,
                job_log_bus=self._job_log_bus,
                webhook_secret=self._webhook_secret,
                file_extraction=self._file_extraction,
            )
        except Exception:
            log.exception("sync.worker.job_task_error", job_id=str(job.job_id))

    async def _fill_slots(self) -> None:
        """Picke séquentiellement jusqu'à remplir les slots libres.

        Les tasks terminées sont purgées d'abord ; le gate de charge est
        re-consulté avant chaque pick (un job libéré pendant la surcharge ne
        doit pas être remplacé)."""
        self._job_tasks = {t for t in self._job_tasks if not t.done()}
        while len(self._job_tasks) < self._max_jobs():
            if not self._gate_allows_pickup():
                return
            job = await pick_next_pending_job(self._config_pool)
            if job is None:
                return
            task = asyncio.create_task(self._run_job(job), name=f"sync-job-{job.job_id}")
            self._job_tasks.add(task)
            # Callback et non fin de `_run_job` : `_fill_slots` ne libère le slot
            # que si la task est `done()`, ce qu'elle n'est pas encore de l'intérieur.
            task.add_done_callback(lambda _task: self._wake_event.set())

    async def _cycle(self) -> None:
        """Un cycle : scheduling, remplissage des slots de jobs, entretiens."""
        from rag.services.webhooks import purge_old_webhook_calls

        await schedule_due_sources(
            self._config_pool,
            default_interval_seconds=self._default_sync_interval,
        )
        await self._fill_slots()
        try:
            await purge_old_webhook_calls(self._config_pool)
        except Exception:
            log.warning("sync.worker.purge_webhook_calls_failed")
        try:
            from rag.services.search_test import purge_old_runs

            await purge_old_runs(self._config_pool)
        except Exception:
            log.warning("sync.worker.purge_search_test_runs_failed")
        try:
            from rag.services.circuit_breaker import auto_close_expired_circuits

            await auto_close_expired_circuits(self._config_pool)
        except Exception:
            log.warning("sync.worker.circuit_breaker_cleanup_failed")

    async def _run(self) -> None:
        """Boucle principale. Catch toutes les exceptions de cycle pour
        ne pas tuer le worker — chaque cycle est isolé.
        """
        while not self._stop_event.is_set():
            try:
                await self._cycle()
            except Exception:
                log.exception("sync.worker.cycle_error")

            await self._refill_until_next_cycle()

    async def _refill_until_next_cycle(self) -> None:
        """Attend le cycle suivant en remplissant les slots dès qu'un job finit.

        L'échéance est fixée à l'entrée : une rafale de jobs courts ne doit pas
        repousser indéfiniment la planification et les entretiens du cycle."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._poll_interval
        while not self._stop_event.is_set():
            # Seule l'attente est bornée : interrompre un remplissage pourrait
            # laisser en `running` un job pické que personne n'exécute.
            try:
                async with asyncio.timeout_at(deadline):
                    await self._wake_event.wait()
            except TimeoutError:
                return
            self._wake_event.clear()
            if not self._stop_event.is_set():
                await self._refill_slots()

    async def _refill_slots(self) -> None:
        """Remplissage hors cycle ; une erreur attend simplement le cycle suivant."""
        try:
            await self._fill_slots()
        except Exception:
            log.exception("sync.worker.refill_error")
