"""Exécution d'un extracteur dans un processus séparé et borné.

Les parseurs lisent des fichiers non fiables : un plantage natif, une boucle ou
une explosion mémoire ne doit toucher ni l'API ni les autres jobs. Un thread ne
le permettrait pas, il ne se tue pas et partage la mémoire du service.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from dataclasses import dataclass

import structlog
from pydantic import ValidationError

from rag.extraction.contract import ExtractorConfig, SourceFile
from rag.extraction.document import ExtractedDocument
from rag.extraction.errors import (
    ExtractionFailedError,
    ExtractionResourceLimitError,
    ExtractionTimeoutError,
    error_from_code,
)

log = structlog.get_logger(__name__)

_CHILD_MODULE = "rag.extraction.sandbox_child"


@dataclass(frozen=True)
class ExtractionLimits:
    timeout_seconds: int
    memory_bytes: int


async def run_isolated(
    module: str, source: SourceFile, config: ExtractorConfig, limits: ExtractionLimits
) -> ExtractedDocument:
    """Extrait `source` avec l'`EXTRACTOR` de `module` (issu du registre)."""
    header = json.dumps(
        {
            "module": module,
            "name": source.name,
            "extension": source.extension,
            "config": config.model_dump_json(),
            "memory_bytes": limits.memory_bytes,
            "cpu_seconds": limits.timeout_seconds,
        }
    )
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-P",
        "-B",
        "-m",
        _CHILD_MODULE,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        # Un parseur peut y écrire des extraits du document : rien n'est gardé.
        stderr=asyncio.subprocess.DEVNULL,
        # Environnement reconstruit et non hérité : il porte la master key et les
        # accès base, qu'un parseur compromis n'a pas à voir.
        env={"PYTHONPATH": os.pathsep.join(p for p in sys.path if p), "LANG": "C.UTF-8"},
        cwd="/",
    )
    try:
        async with asyncio.timeout(limits.timeout_seconds):
            stdout, _ = await process.communicate(header.encode() + b"\n" + source.content)
    except TimeoutError as exc:
        raise ExtractionTimeoutError(
            f"extraction interrompue après {limits.timeout_seconds} s"
        ) from exc
    finally:
        # Couvre aussi l'annulation à l'arrêt du service : jamais d'orphelin.
        if process.returncode is None:
            process.kill()
            await process.wait()
    return _parse_result(module, process.returncode, stdout)


def _parse_result(module: str, returncode: int | None, stdout: bytes) -> ExtractedDocument:
    if returncode != 0:
        log.warning("extraction.process_died", module=module, returncode=returncode)
        raise ExtractionResourceLimitError(
            "l'extraction a dépassé les ressources autorisées ou s'est arrêtée anormalement"
        )
    try:
        result = json.loads(stdout)
        if "error" in result:
            if "detail" in result:
                log.warning("extraction.unexpected_error", module=module, detail=result["detail"])
            raise error_from_code(result["error"], result["message"])
        return ExtractedDocument.model_validate(result["document"])
    except (ValueError, KeyError, TypeError, ValidationError) as exc:
        raise ExtractionFailedError("l'extracteur a rendu un résultat invalide") from exc
