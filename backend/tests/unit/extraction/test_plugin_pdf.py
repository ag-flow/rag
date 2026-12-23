from __future__ import annotations

from typing import Any

import pytest

from rag.extraction import errors as err
from rag.extraction.contract import SourceFile
from rag.extraction.document import ExtractedDocument
from rag.extraction.markdown import render_document
from rag.extraction.plugins.pdf import EXTRACTOR, PdfConfig
from tests.extraction_samples.files import SCANNED, make_pdf, pdf_text

LONG = "Une phrase nettement plus longue que le minimum"
OUTLINED = "100 100 m 120 140 160 140 180 100 c f"


def _extract(*pages: str, trailer: str = "", **config: Any) -> ExtractedDocument:
    content = make_pdf(pages, trailer=trailer)
    return EXTRACTOR.extract(SourceFile("x.pdf", ".pdf", content), PdfConfig(**config))


def test_native_text_keeps_real_page_numbers() -> None:
    document = _extract(pdf_text(LONG), "", pdf_text("court"))
    assert render_document(document) == f"# Page 1\n\n{LONG}\n\n# Page 3\n\ncourt\n"
    assert (document.metadata, document.notices) == ({"page_count": 3}, ())


def test_mixed_pdf_is_indexed_and_scanned_pages_signalled() -> None:
    document = _extract(pdf_text(LONG), SCANNED, SCANNED + " " + pdf_text(LONG))
    assert [s.number for s in document.sections] == [1, 3]
    assert (document.notices[0].code, document.notices[0].locations) == ("ocr_required", (2,))


@pytest.mark.parametrize(
    "pages",
    [
        (SCANNED,),
        # Un numéro de page posé sur le scan n'en fait pas un document lisible.
        (SCANNED + " " + pdf_text("1"), SCANNED + " " + pdf_text("2")),
        (OUTLINED,),
    ],
)
def test_pdf_without_native_text_requires_ocr(pages: tuple[str, ...]) -> None:
    with pytest.raises(err.OcrRequiredError):
        _extract(*pages)


def test_scan_threshold_follows_the_strategy() -> None:
    page = SCANNED + " " + pdf_text("Tampon")
    assert _extract(page, min_page_chars=3).sections[0].content == "Tampon"


def test_blank_pdf_is_refused_without_asking_for_ocr() -> None:
    with pytest.raises(err.NoExtractableTextError):
        _extract("")


@pytest.mark.parametrize("handler", ["/Standard", "/Inconnu"])
def test_encrypted_pdf_is_reported_as_protected(handler: str) -> None:
    key = "00" * 32
    encrypt = f"/Encrypt << /Filter {handler} /V 1 /R 2 /P -4 /O <{key}> /U <{key}> >>"
    with pytest.raises(err.FileProtectedError):
        _extract(pdf_text(LONG), trailer=f"{encrypt} /ID [<00> <00>]")


@pytest.mark.parametrize("content", [b"%PDF-1.4\n%%EOF", b"%PDF-1.4 " + b"\xff" * 200])
def test_corrupted_pdf_is_refused(content: bytes) -> None:
    with pytest.raises(err.FileInvalidError):
        EXTRACTOR.extract(SourceFile("x.pdf", ".pdf", content), PdfConfig())
