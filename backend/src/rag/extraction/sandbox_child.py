"""Processus d'extraction : un fichier sur l'entrée standard, un JSON en sortie."""

from __future__ import annotations

import json
import os
import resource
import sys
from typing import Any

from rag.extraction.contract import SourceFile, validate_params
from rag.extraction.errors import (
    ExtractedTextTooLargeError,
    ExtractionError,
    ExtractionFailedError,
    ExtractionResourceLimitError,
)
from rag.extraction.registry import load_extractor

# Le parent tient la réponse en mémoire : sans borne, un petit fichier piégé
# pourrait y faire grossir le service au lieu de ce processus.
_MAX_OUTPUT_CHARS = 64 * 1024 * 1024


def _apply_limits(memory_bytes: int, cpu_seconds: int) -> None:
    resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))
    # Filet si le parent meurt sans pouvoir tuer ce processus.
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds))
    # Un extracteur lit et répond : aucun fichier à écrire, aucun vidage mémoire
    # qui recopierait le document sur le disque.
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def _extract(header: dict[str, Any], content: bytes) -> dict[str, Any]:
    try:
        extractor = load_extractor(header["module"])
        config = validate_params(extractor.manifest, json.loads(header["config"]))
        source = SourceFile(name=header["name"], extension=header["extension"], content=content)
        document = extractor.extract(source, config)
        return {"document": document.model_dump(mode="json")}
    except ExtractionError as exc:
        return {"error": exc.code, "message": str(exc)}
    except MemoryError:
        return {
            "error": ExtractionResourceLimitError.code,
            "message": "l'extraction a dépassé la mémoire autorisée",
        }
    except Exception as exc:
        # Type seul : le message d'un parseur peut citer le contenu du document.
        return {
            "error": ExtractionFailedError.code,
            "message": "l'extraction a échoué sur ce fichier",
            "detail": type(exc).__name__,
        }


def main() -> None:
    # La sortie réelle est mise de côté : un `print` de bibliothèque irait sinon
    # corrompre le résultat.
    output = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)
    header = json.loads(sys.stdin.buffer.readline())
    _apply_limits(header["memory_bytes"], header["cpu_seconds"])
    result = json.dumps(_extract(header, sys.stdin.buffer.read()))
    if len(result) > _MAX_OUTPUT_CHARS:
        error = ExtractedTextTooLargeError("le texte extrait est trop volumineux")
        result = json.dumps({"error": error.code, "message": str(error)})
    output.write(result)
    output.flush()


if __name__ == "__main__":
    main()
