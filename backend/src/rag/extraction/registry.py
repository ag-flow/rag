from __future__ import annotations

import importlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import structlog

from rag.extraction.contract import Extractor, ExtractorManifest
from rag.extraction.errors import ExtractorNotInstalledError, ExtractorUnavailableError

log = structlog.get_logger(__name__)

# Liste blanche EN DUR : seul du code livré avec ragflow est importé. Ni scan de
# répertoire, ni entry points, ni nom de module venu de la configuration, sans
# quoi un fichier déposé ou une valeur en base deviendrait du code exécuté.
BUILTIN_MODULES: tuple[str, ...] = (
    "rag.extraction.plugins.docx",
    "rag.extraction.plugins.pptx",
    "rag.extraction.plugins.pdf",
    "rag.extraction.plugins.image",
)


@dataclass(frozen=True)
class UnavailableModule:
    """Module autorisé que le démarrage n'a pas pu enregistrer."""

    module: str
    reason: str


class ExtractorRegistry:
    """Extracteurs installés, figés au démarrage du service."""

    def __init__(
        self, extractors: Mapping[str, Extractor], unavailable: Sequence[UnavailableModule] = ()
    ) -> None:
        self._modules = {e.manifest.slug: module for module, e in extractors.items()}
        self._extractors = {e.manifest.slug: e for e in extractors.values()}
        self.unavailable = tuple(unavailable)

    def manifests(self) -> list[ExtractorManifest]:
        return [self._extractors[slug].manifest for slug in sorted(self._extractors)]

    def is_installed(self, slug: str) -> bool:
        return slug in self._extractors

    def get(self, slug: str) -> Extractor:
        extractor = self._extractors.get(slug)
        if extractor is None:
            raise ExtractorNotInstalledError(f"extracteur non installé : {slug!r}")
        return extractor

    def module_of(self, slug: str) -> str:
        """Module autorisé d'un extracteur, pour le recharger dans son processus."""
        self.get(slug)
        return self._modules[slug]

    def check_health(self, slug: str) -> None:
        extractor = self.get(slug)
        try:
            extractor.healthcheck()
        except Exception as exc:
            log.warning("extractor.unhealthy", extractor=slug, error=repr(exc))
            raise ExtractorUnavailableError(f"extracteur indisponible : {slug!r}") from exc


def load_registry(modules: Sequence[str] = BUILTIN_MODULES) -> ExtractorRegistry:
    """Importe les modules autorisés et enregistre leur `EXTRACTOR`.

    Un plugin défaillant est écarté et déclaré, sans arrêter le service : la
    recherche ne doit pas tomber parce qu'une bibliothèque de parsing manque.
    """
    extractors: dict[str, Extractor] = {}
    unavailable: list[UnavailableModule] = []
    for module in modules:
        try:
            extractor = load_extractor(module)
            slug = extractor.manifest.slug
            if slug in {e.manifest.slug for e in extractors.values()}:
                raise ValueError(f"slug déjà enregistré : {slug!r}")
        except Exception as exc:
            log.error("extractor.load_failed", module=module, exc_info=True)
            unavailable.append(UnavailableModule(module=module, reason=type(exc).__name__))
            continue
        extractors[module] = extractor
    log.info(
        "extractor.registry_loaded",
        extractors=sorted(e.manifest.slug for e in extractors.values()),
        unavailable=len(unavailable),
    )
    return ExtractorRegistry(extractors, unavailable)


def load_extractor(module: str) -> Extractor:
    """Importe UN module déjà autorisé et vérifie son `EXTRACTOR`."""
    candidate = getattr(importlib.import_module(module), "EXTRACTOR", None)
    if not isinstance(candidate, Extractor):
        raise TypeError(f"{module} n'expose pas d'EXTRACTOR conforme au contrat")
    if not isinstance(candidate.manifest, ExtractorManifest):
        raise TypeError(f"{module} : manifeste non conforme")
    return candidate
