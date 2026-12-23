"""Extracteur qui se comporte mal à la demande, pour éprouver le processus isolé."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable

from rag.extraction.contract import ExtractorConfig, ExtractorManifest, SourceFile
from rag.extraction.document import ExtractedDocument, ExtractedSection
from rag.extraction.errors import FileInvalidError

SAMPLE_MODULE = "tests.extraction_samples.hostile"


class HostileConfig(ExtractorConfig):
    pass


def _sleep() -> str:
    time.sleep(60)
    return ""


def _spin() -> str:
    while True:
        pass


def _refuse() -> str:
    raise FileInvalidError("fichier refusé")


def _leak() -> str:
    raise RuntimeError("contenu confidentiel")


def _crash() -> str:
    os._exit(3)


def _write() -> str:
    path = "/tmp/rag-extraction-write"  # noqa: S108 — l'écriture doit échouer
    with open(path, "w") as file:
        file.write("x")
    return "écrit"


def _print() -> str:
    print("bruit de bibliothèque")
    return "propre"


_BEHAVIOURS: dict[str, Callable[[], str]] = {
    "sleep": _sleep,
    "spin": _spin,
    "refuse": _refuse,
    "leak": _leak,
    "crash": _crash,
    "write": _write,
    "print": _print,
    "memory": lambda: str(len(bytearray(2 * 1024**3))),
    "flood": lambda: "x" * (65 * 1024 * 1024),
    "environment": lambda: json.dumps(dict(os.environ)),
}


class HostileExtractor:
    manifest = ExtractorManifest(
        slug="hostile",
        label="Hostile",
        version="1.0.0",
        extensions=frozenset({".docx"}),
        mime_types=frozenset({"application/x-hostile"}),
        capabilities=frozenset(),
        config_model=HostileConfig,
    )

    def extract(self, source: SourceFile, config: ExtractorConfig) -> ExtractedDocument:
        text = _BEHAVIOURS[source.content.decode()]()
        return ExtractedDocument(
            source_format="docx",
            extractor_slug="hostile",
            extractor_version="1.0.0",
            sections=(ExtractedSection(kind="section", content=text),),
        )

    def healthcheck(self) -> None:
        return


EXTRACTOR = HostileExtractor()
