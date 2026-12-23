from __future__ import annotations

from pydantic import Field

from rag.extraction.contract import ExtractorConfig, ExtractorManifest, SourceFile
from rag.extraction.document import ExtractedDocument, ExtractedSection

SAMPLE_MODULE = "tests.extraction_samples.slides"


class SlidesConfig(ExtractorConfig):
    include_notes: bool = True
    max_slides: int = Field(default=100, ge=1)
    skipped: tuple[int, ...] = ()


class SlidesExtractor:
    def __init__(self) -> None:
        self.failure: Exception | None = None
        self.manifest = ExtractorManifest(
            slug="slides",
            label="Diapositives",
            version="1.2.0",
            extensions=frozenset({".pptx", ".odp"}),
            mime_types=frozenset({"application/x-slides"}),
            capabilities=frozenset({"notes"}),
            config_model=SlidesConfig,
        )

    def extract(self, source: SourceFile, config: ExtractorConfig) -> ExtractedDocument:
        lines = source.content.decode().splitlines()
        return ExtractedDocument(
            source_format=source.extension.lstrip("."),
            extractor_slug=self.manifest.slug,
            extractor_version=self.manifest.version,
            sections=tuple(
                ExtractedSection(kind="slide", number=number, content=line)
                for number, line in enumerate(lines, start=1)
            ),
        )

    def healthcheck(self) -> None:
        if self.failure is not None:
            raise self.failure


EXTRACTOR = SlidesExtractor()
