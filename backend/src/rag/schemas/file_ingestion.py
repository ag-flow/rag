from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from rag.schemas.workspace import _PATH_MAX_LEN, _WS_NAME_MAX, _validate_source_url


class FileOptions(BaseModel):
    """Champs texte accompagnant un fichier déposé."""

    model_config = ConfigDict(extra="forbid")

    path: str | None = Field(
        default=None,
        max_length=_PATH_MAX_LEN,
        description="Chemin du document dans le workspace. Absent : le nom du fichier.",
    )
    title: str | None = Field(default=None, max_length=512)
    extractor_strategy: str | None = Field(
        default=None,
        max_length=140,
        description="Slug d'une stratégie d'extraction (`extract.…`). Absent : association "
        "de l'extension dans le workspace, sinon association globale.",
    )
    chunking_strategy: str | None = Field(
        default=None,
        max_length=128,
        description="Slug d'une stratégie de chunking. Absent : résolution habituelle.",
    )
    source_url: str | None = Field(
        default=None, description="URL de consultation de l'original (http ou https)."
    )
    force: bool = Field(
        default=False, description="Réindexe même si le texte extrait est inchangé."
    )

    @field_validator(
        "path", "title", "extractor_strategy", "chunking_strategy", "source_url", mode="before"
    )
    @classmethod
    def _empty_is_none(cls, v: object) -> object:
        if isinstance(v, str) and "\x00" in v:
            raise ValueError("caractère NUL interdit")  # PostgreSQL le refuserait
        # Un formulaire HTML envoie "" pour un champ laissé vide.
        return None if v == "" else v

    @field_validator("source_url")
    @classmethod
    def _source_url(cls, v: str | None) -> str | None:
        return _validate_source_url(v)


class WorkspaceFileOptions(FileOptions):
    """Variante par clé API : le workspace est un paramètre d'appel."""

    workspace: str = Field(min_length=1, max_length=_WS_NAME_MAX)
