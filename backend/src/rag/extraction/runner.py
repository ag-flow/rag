"""Extraction d'un fichier avec les moyens du service : registre et limites."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from rag.extraction.contract import ExtractorConfig, SourceFile
from rag.extraction.document import ExtractedDocument
from rag.extraction.registry import ExtractorRegistry
from rag.extraction.sandbox import ExtractionLimits, run_isolated


@dataclass(frozen=True)
class FileExtraction:
    registry: ExtractorRegistry
    limits: ExtractionLimits

    async def run(
        self, extractor_slug: str, source: SourceFile, config: ExtractorConfig
    ) -> ExtractedDocument:
        module = self.registry.module_of(extractor_slug)
        return await run_isolated(module, source, config, self.limits)


def extraction_report(document: ExtractedDocument) -> dict[str, Any]:
    """Bilan montrable d'une extraction : tout sauf le texte du document."""
    status = "no_text" if not document.textual else "partial" if document.notices else "complete"
    return {
        "status": status,
        "format": document.source_format,
        "extractor": document.extractor_slug,
        "extractor_version": document.extractor_version,
        "sections": len(document.sections),
        "metadata": {k: v for k, v in document.metadata.items() if v is not None},
        "notices": [n.model_dump(mode="json") for n in document.notices],
    }
