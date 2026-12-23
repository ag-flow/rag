from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, ValidationError

from rag.extraction.document import ExtractedDocument
from rag.extraction.errors import InvalidExtensionError, InvalidExtractorParamsError

_SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_EXTENSION_RE = re.compile(r"\.[a-z0-9]{1,16}")
_MIME_RE = re.compile(r"[a-z0-9.+-]+/[a-z0-9.+-]+")


def normalize_extension(raw: str) -> str:
    """Forme canonique `.pptx` depuis `.pptx`, `pptx` ou `PPTX`."""
    lowered = raw.strip().lower()
    extension = lowered if lowered.startswith(".") else f".{lowered}"
    if _EXTENSION_RE.fullmatch(extension) is None:
        raise InvalidExtensionError(f"extension invalide : {raw!r}")
    return extension


class ExtractorConfig(BaseModel):
    """Base du schéma de paramètres d'un extracteur : clés inconnues refusées."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


@dataclass(frozen=True)
class ExtractorManifest:
    """Ce qu'un plugin installé sait faire ; ne porte aucune configuration."""

    slug: str
    label: str
    version: str
    extensions: frozenset[str]
    mime_types: frozenset[str]
    config_model: type[ExtractorConfig]
    capabilities: frozenset[str] = field(default_factory=frozenset)

    def __post_init__(self) -> None:
        if _SLUG_RE.fullmatch(self.slug) is None:
            raise ValueError(f"slug d'extracteur invalide : {self.slug!r}")
        if not self.label.strip() or not self.version.strip():
            raise ValueError("label et version sont obligatoires")
        if not self.extensions or not self.mime_types:
            raise ValueError("au moins une extension et un type MIME sont obligatoires")
        for extension in self.extensions:
            if _EXTENSION_RE.fullmatch(extension) is None:
                raise ValueError(f"extension non canonique : {extension!r}")
        for mime_type in self.mime_types:
            if _MIME_RE.fullmatch(mime_type) is None:
                raise ValueError(f"type MIME invalide : {mime_type!r}")
        self._check_config_model()

    def _check_config_model(self) -> None:
        if not issubclass(self.config_model, ExtractorConfig):
            raise ValueError("config_model doit hériter d'ExtractorConfig")
        # Hériter ne suffit pas : un plugin peut redéfinir model_config, et une
        # clé mal orthographiée serait alors ignorée en silence.
        if self.config_model.model_config.get("extra") != "forbid":
            raise ValueError("config_model doit refuser les clés inconnues")


@dataclass(frozen=True)
class SourceFile:
    """Fichier à extraire. `name` est une métadonnée non fiable, jamais un chemin."""

    name: str
    extension: str
    content: bytes = field(repr=False)


@runtime_checkable
class Extractor(Protocol):
    """Contrat d'un plugin d'extraction.

    `extract` et `healthcheck` sont synchrones : les bibliothèques de parsing le
    sont, et l'appelant doit de toute façon les isoler de la boucle asyncio.
    """

    @property
    def manifest(self) -> ExtractorManifest: ...

    def extract(self, source: SourceFile, config: ExtractorConfig) -> ExtractedDocument: ...

    def healthcheck(self) -> None:
        """Lève une exception si le plugin ne peut pas fonctionner."""
        ...


def validate_params(manifest: ExtractorManifest, params: dict[str, Any]) -> ExtractorConfig:
    """Valide des paramètres persistés ou saisis contre le schéma du plugin.

    Partagé plutôt que réimplémenté par chaque plugin, pour qu'aucun ne puisse
    relâcher la règle. Passe par le JSON : en mode strict, pydantic n'accepte
    énumérations et tuples sous leur forme sérialisée que depuis du JSON.
    """
    try:
        return manifest.config_model.model_validate_json(json.dumps(params))
    except ValidationError as exc:
        # `input` est omis : la valeur refusée n'a pas à être renvoyée ni journalisée.
        details = "; ".join(
            f"{'.'.join(str(part) for part in e['loc']) or '(racine)'} : {e['msg']}"
            for e in exc.errors(include_url=False, include_input=False)
        )
        raise InvalidExtractorParamsError(
            f"paramètres invalides pour {manifest.slug!r} — {details}"
        ) from exc
