from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Scope = Literal["global", "workspace"]
ExtractorStatus = Literal["available", "disabled", "not_installed"]


class ExtractorOut(BaseModel):
    slug: str
    label: str
    version: str
    extensions: list[str]
    mime_types: list[str]
    capabilities: list[str]
    config_schema: dict[str, Any]
    enabled: bool
    healthy: bool


class UnavailableModuleOut(BaseModel):
    module: str
    reason: str


class ExtractorCatalogOut(BaseModel):
    extractors: list[ExtractorOut]
    unavailable_modules: list[UnavailableModuleOut]
    upload_max_bytes: int


class ExtractorPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


class ExtractionStrategyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=128)
    extractor_slug: str = Field(min_length=1, max_length=64)
    params: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class ExtractionStrategyPatch(BaseModel):
    """`extractor_slug` et `slug` sont figés à la création."""

    model_config = ConfigDict(extra="forbid")

    label: str | None = Field(default=None, min_length=1, max_length=128)
    params: dict[str, Any] | None = None
    enabled: bool | None = None


class ExtractionStrategyOut(BaseModel):
    id: UUID
    scope: Scope
    label: str
    slug: str
    extractor_slug: str
    extractor_status: ExtractorStatus
    params: dict[str, Any]
    enabled: bool
    used_by_extensions: int
    created_at: datetime
    updated_at: datetime


class ExtractionTrialOut(BaseModel):
    """`strategy_origin` : demandée, ou issue de l'association workspace/globale."""

    strategy_slug: str
    strategy_origin: Literal["explicit", "workspace", "global"]
    duration_ms: int
    report: dict[str, Any]
    markdown: str
    truncated: bool


class ExtractionFailureOut(BaseModel):
    job_id: UUID
    workspace_name: str
    path: str
    finished_at: datetime | None
    error: str
    message: str


class ExtensionBindingSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    strategy_id: UUID


class ExtensionBindingOut(BaseModel):
    """Association effective : `binding_scope` et `strategy_scope` disent d'où
    vient chaque valeur (une stratégie globale peut être surchargée par le
    workspace sans que l'association le soit)."""

    extension: str
    binding_scope: Scope
    strategy_id: UUID
    strategy_slug: str
    strategy_scope: Scope
    strategy_enabled: bool
    extractor_slug: str
    extractor_status: ExtractorStatus
