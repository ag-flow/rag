from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict

from rag.extraction.contract import ExtractorConfig, normalize_extension, validate_params
from rag.extraction.errors import InvalidExtensionError, InvalidExtractorParamsError
from tests.extraction_samples.slides import EXTRACTOR, SlidesConfig

MANIFEST = EXTRACTOR.manifest


class _LooseConfig(ExtractorConfig):
    model_config = ConfigDict(extra="ignore")


class _ForeignConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")


@pytest.mark.parametrize("raw", [".pptx", "pptx", "PPTX", " .PpTx "])
def test_normalize_extension_variants_give_canonical_form(raw: str) -> None:
    assert normalize_extension(raw) == ".pptx"


@pytest.mark.parametrize("raw", ["", ".", "../etc", "a/b", ".tar.gz", "x" * 17, "pp tx", ".é"])
def test_normalize_extension_malformed_is_rejected(raw: str) -> None:
    with pytest.raises(InvalidExtensionError):
        normalize_extension(raw)


@pytest.mark.parametrize(
    "change",
    [
        {"slug": "Slides"},
        {"slug": "../slides"},
        {"label": " "},
        {"version": ""},
        {"extensions": frozenset()},
        {"extensions": frozenset({"pptx"})},
        {"mime_types": frozenset()},
        {"mime_types": frozenset({"pptx"})},
        {"config_model": _LooseConfig},
        {"config_model": _ForeignConfig},
    ],
)
def test_manifest_non_conforming_is_rejected(change: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        replace(MANIFEST, **change)


def test_validate_params_returns_typed_config_with_defaults() -> None:
    config = validate_params(MANIFEST, {"max_slides": 7, "skipped": [2, 3]})
    assert config == SlidesConfig(include_notes=True, max_slides=7, skipped=(2, 3))


@pytest.mark.parametrize(
    ("params", "field"),
    [
        ({"max_slide": 7}, "max_slide"),
        ({"max_slides": 0}, "max_slides"),
        ({"max_slides": "7"}, "max_slides"),
        ({"include_notes": 1}, "include_notes"),
    ],
)
def test_validate_params_invalid_names_the_field(params: dict[str, Any], field: str) -> None:
    with pytest.raises(InvalidExtractorParamsError, match=field):
        validate_params(MANIFEST, params)


def test_validate_params_error_does_not_echo_the_value() -> None:
    with pytest.raises(InvalidExtractorParamsError) as caught:
        validate_params(MANIFEST, {"max_slides": "valeur-sensible"})
    assert "valeur-sensible" not in str(caught.value)
