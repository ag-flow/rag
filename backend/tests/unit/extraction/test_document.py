from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from rag.extraction.document import ExtractedDocument, ExtractedSection


def _document(**overrides: Any) -> ExtractedDocument:
    values: dict[str, Any] = {
        "source_format": "docx",
        "extractor_slug": "docx",
        "extractor_version": "1.0.0",
        "sections": (ExtractedSection(kind="section", content="texte"),),
        **overrides,
    }
    return ExtractedDocument(**values)


def test_text_is_cleaned_of_what_postgres_refuses() -> None:
    section = ExtractedSection(kind="section", title=" a\n b ", content="x\x00y\x0bz\ud800\r\nfin")
    assert (section.title, section.content) == ("a b", "xy\nz?\nfin")


@pytest.mark.parametrize(
    "section",
    [
        {"kind": "page", "content": "sans numéro"},
        {"kind": "section", "number": 1, "content": "numéro en trop"},
        {"kind": "section", "title": "  ", "content": ""},
        {"kind": "section", "title": "T", "level": 7},
    ],
)
def test_section_incoherent_is_refused(section: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ExtractedSection(**section)


def _page(number: int) -> ExtractedSection:
    return ExtractedSection(kind="page", number=number, content="x")


@pytest.mark.parametrize(
    "overrides",
    [
        {"sections": ()},
        {"textual": False},
        {"sections": (_page(2), _page(1))},
        {"sections": (_page(1), _page(1))},
        {"source_format": ".docx"},
    ],
)
def test_document_incoherent_is_refused(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        _document(**overrides)


def test_document_without_text_carries_no_section() -> None:
    assert _document(textual=False, sections=()).sections == ()
