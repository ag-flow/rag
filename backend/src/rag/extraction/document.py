from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

MetadataValue = str | int | float | bool | None


class ExtractedSection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["section", "page", "slide"]
    title: str | None = None
    content: str
    metadata: dict[str, MetadataValue] = {}


class ExtractedDocument(BaseModel):
    """Sortie commune de tous les extracteurs ; `sections` suit l'ordre de lecture."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    title: str | None = None
    source_format: str
    extractor_slug: str
    extractor_version: str
    metadata: dict[str, MetadataValue] = {}
    sections: tuple[ExtractedSection, ...]
