from __future__ import annotations

import re
from itertools import pairwise
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

MetadataValue = str | int | float | bool | None

# Tabulation et saut de ligne sont les seuls caractères de contrôle gardés : un
# NUL ferait refuser le texte entier par PostgreSQL.
_LINE_BREAKS = re.compile(r"\r\n|[\r\x0b\x0c]")
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def clean_text(value: Any) -> Any:
    """Rend un texte de parseur stockable : ni contrôle, ni demi-codet isolé."""
    if not isinstance(value, str):
        return value
    # Word et PowerPoint notent un retour à la ligne forcé par \v ou \f.
    text = _LINE_BREAKS.sub("\n", value)
    text = text.encode("utf-8", "replace").decode("utf-8")
    return _CONTROL_CHARS.sub("", text).strip("\n")


def clean_title(value: Any) -> Any:
    """Titre sur une seule ligne ; un titre blanc équivaut à une absence."""
    cleaned = clean_text(value)
    if not isinstance(cleaned, str):
        return cleaned
    return " ".join(cleaned.split()) or None


Title = Annotated[str | None, BeforeValidator(clean_title)]
Text = Annotated[str, BeforeValidator(clean_text)]


class ExtractionNotice(BaseModel):
    """Contenu volontairement laissé de côté, à signaler sur le job."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: Literal["ocr_required", "visuals_ignored"]
    # Numéros de pages ou de diapositives ; vide = le document entier.
    locations: tuple[int, ...] = ()


class ExtractedSection(BaseModel):
    """Unité ordonnée d'un document.

    `content` est du Markdown produit par l'extracteur, texte source échappé
    (`rag.extraction.markdown`). Pages et diapositives portent leur numéro réel.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["section", "page", "slide"]
    number: int | None = Field(default=None, ge=1)
    title: Title = None
    level: int = Field(default=1, ge=1, le=6)
    content: Text = ""
    metadata: dict[str, MetadataValue] = {}

    @model_validator(mode="after")
    def _check(self) -> Self:
        if (self.kind == "section") != (self.number is None):
            raise ValueError("number est requis pour une page ou une diapositive, et elles seules")
        if self.title is None and not self.content.strip():
            raise ValueError("une section porte un titre ou un contenu")
        return self


class ExtractedDocument(BaseModel):
    """Sortie commune de tous les extracteurs ; `sections` suit l'ordre de lecture.

    `title` est un titre VISIBLE dans le document. Celui des propriétés du
    fichier, souvent périmé ou générique, n'a sa place que dans `metadata`.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    title: Title = None
    source_format: str = Field(pattern=r"^[a-z0-9]{1,16}$")
    extractor_slug: str = Field(min_length=1)
    extractor_version: str = Field(min_length=1)
    # Faux pour un format reconnu mais sans texte (image) : un résultat valide,
    # à ne jamais confondre avec une extraction vide, qui est une erreur.
    textual: bool = True
    metadata: dict[str, MetadataValue] = {}
    notices: tuple[ExtractionNotice, ...] = ()
    sections: tuple[ExtractedSection, ...] = ()

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.textual != bool(self.sections):
            raise ValueError("un document textuel porte des sections, un non textuel aucune")
        numbers = [s.number for s in self.sections if s.number is not None]
        if any(a >= b for a, b in pairwise(numbers)):
            raise ValueError("les numéros de pages ou de diapositives doivent être croissants")
        return self
