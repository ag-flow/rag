"""Extracteur PDF : texte natif par page, détection des pages à numériser (OCR)."""

from __future__ import annotations

import io
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, cast

from pdfminer.high_level import extract_pages
from pdfminer.layout import (
    LAParams,
    LTContainer,
    LTCurve,
    LTImage,
    LTLine,
    LTPage,
    LTRect,
    LTTextBox,
)
from pdfminer.pdfdocument import PDFEncryptionError
from pydantic import Field

from rag.extraction.contract import ExtractorConfig, ExtractorManifest, SourceFile
from rag.extraction.document import ExtractedDocument, ExtractedSection, ExtractionNotice
from rag.extraction.errors import (
    FileInvalidError,
    FileProtectedError,
    NoExtractableTextError,
    OcrRequiredError,
)
from rag.extraction.markdown import escape_text

# Caractère sans correspondance Unicode dans la police : illisible, donc à ne
# compter ni comme du texte ni comme du contenu.
_UNMAPPED_CHAR = re.compile(r"\(cid:\d+\)")


class PdfConfig(ExtractorConfig):
    min_page_chars: int = Field(
        default=20,
        ge=1,
        le=1000,
        title="Texte minimal d'une page",
        description="Sous ce nombre de caractères, une page qui porte une image est "
        "considérée comme numérisée et signalée pour OCR.",
    )


@dataclass(frozen=True)
class _Page:
    text: str
    has_image: bool
    has_drawing: bool

    def needs_ocr(self, min_chars: int) -> bool:
        length = len("".join(self.text.split()))
        # Un texte vectorisé n'est fait que de courbes. Sur une page qui porte déjà
        # du texte elles ne prouvent rien : ce sont des filets ou un décor.
        return (self.has_image and length < min_chars) or (self.has_drawing and not length)


class PdfExtractor:
    manifest = ExtractorManifest(
        slug="pdf",
        label="PDF (texte natif)",
        version="1.0.0",
        extensions=frozenset({".pdf"}),
        mime_types=frozenset({"application/pdf"}),
        capabilities=frozenset({"pages", "scan-detection"}),
        config_model=PdfConfig,
    )

    def extract(self, source: SourceFile, config: ExtractorConfig) -> ExtractedDocument:
        config = cast(PdfConfig, config)
        pages = _read_pages(source.content)
        scanned = [n for n, p in enumerate(pages, 1) if p.needs_ocr(config.min_page_chars)]
        # Un tampon ou un numéro de page posé sur chaque image ne fait pas un texte :
        # l'indexer laisserait croire que le document a été lu.
        if scanned and not any(p.text for n, p in enumerate(pages, 1) if n not in scanned):
            raise OcrRequiredError(f"PDF numérisé : OCR requis pour {len(scanned)} page(s)")
        sections = [
            ExtractedSection(kind="page", number=number, content=escape_text(page.text))
            for number, page in enumerate(pages, start=1)
            if page.text
        ]
        if not sections:
            raise NoExtractableTextError("le PDF ne contient aucun texte")
        notice = ExtractionNotice(code="ocr_required", locations=tuple(scanned))
        return ExtractedDocument(
            source_format="pdf",
            extractor_slug=self.manifest.slug,
            extractor_version=self.manifest.version,
            metadata={"page_count": len(pages)},
            notices=(notice,) if scanned else (),
            sections=tuple(sections),
        )

    def healthcheck(self) -> None:
        LAParams()


def _read_pages(content: bytes) -> list[_Page]:
    # all_texts : beaucoup de générateurs rangent le texte dans des formulaires.
    params = LAParams(all_texts=True)
    try:
        pages = [_read_page(page) for page in extract_pages(io.BytesIO(content), laparams=params)]
    except PDFEncryptionError as exc:
        raise FileProtectedError("le PDF est protégé par mot de passe") from exc
    except MemoryError:
        raise
    except Exception as exc:
        # pdfminer laisse remonter des erreurs Python brutes sur un PDF abîmé.
        raise FileInvalidError("le PDF est corrompu ou illisible") from exc
    if not pages:
        raise FileInvalidError("le PDF ne contient aucune page lisible")
    return pages


def _read_page(page: LTPage) -> _Page:
    texts: list[str] = []
    has_image = has_drawing = False
    for item in _walk(page):
        if isinstance(item, LTTextBox):
            lines = (line.strip() for line in item.get_text().splitlines())
            text = "\n".join(line for line in lines if line)
            texts.append(_UNMAPPED_CHAR.sub("", text).strip())
        elif isinstance(item, LTImage):
            has_image = True
        elif isinstance(item, LTCurve) and not isinstance(item, LTLine | LTRect):
            has_drawing = True
    return _Page("\n\n".join(t for t in texts if t), has_image, has_drawing)


def _walk(container: LTContainer[Any]) -> Iterator[object]:
    for item in container:
        yield item
        if isinstance(item, LTContainer) and not isinstance(item, LTTextBox):
            yield from _walk(item)


EXTRACTOR = PdfExtractor()
