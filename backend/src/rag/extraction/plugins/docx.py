"""Extracteur Word (.docx).

En-têtes et pieds de page sont hors du texte par défaut : répétés à chaque page,
ils se retrouveraient dans les résultats de recherche. Révisions acceptées
incluses, texte supprimé, commentaires et table des matières exclus.
"""

from __future__ import annotations

import io
from typing import Any, cast

import docx
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml.parser import parse_xml

from rag.extraction.contract import ExtractorConfig, ExtractorManifest, SourceFile
from rag.extraction.document import ExtractedDocument, ExtractionNotice
from rag.extraction.errors import FileInvalidError, NoExtractableTextError
from rag.extraction.plugins._docx_body import BodyReader
from rag.extraction.plugins._docx_styles import StyleIndex, xpath

_VISUALS = ".//pic:pic | .//a:graphicData[contains(@uri, '/chart')]"


class DocxConfig(ExtractorConfig):
    include_headers_footers: bool = False
    include_notes: bool = True


class DocxExtractor:
    manifest = ExtractorManifest(
        slug="docx",
        label="Word (.docx)",
        version="1.0.0",
        extensions=frozenset({".docx"}),
        mime_types=frozenset(
            {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
        ),
        capabilities=frozenset({"headings", "lists", "tables", "notes"}),
        config_model=DocxConfig,
    )

    def extract(self, source: SourceFile, config: ExtractorConfig) -> ExtractedDocument:
        config = cast(DocxConfig, config)
        document = _open(source.content)
        notes = _read_notes(document) if config.include_notes else {}
        reader = BodyReader(StyleIndex(document), notes)
        reader.read(document.element.body)
        if config.include_headers_footers:
            reader.add_section("En-têtes et pieds de page", _headers_footers(document))
        if not reader.sections and reader.title is None:
            raise NoExtractableTextError("le document ne contient aucun texte")
        visuals = xpath(document.element.body, _VISUALS)
        return ExtractedDocument(
            title=reader.title if reader.sections else None,
            source_format="docx",
            extractor_slug=self.manifest.slug,
            extractor_version=self.manifest.version,
            metadata={"file_title": document.core_properties.title or None},
            notices=(ExtractionNotice(code="visuals_ignored"),) if visuals else (),
            sections=tuple(reader.sections or reader.title_as_section()),
        )

    def healthcheck(self) -> None:
        docx.Document()


def _open(content: bytes) -> Any:
    try:
        return docx.Document(io.BytesIO(content))
    except MemoryError:
        raise
    except Exception as exc:
        # python-docx n'a pas d'exception de lecture unique : KeyError, ValueError
        # ou erreur lxml selon l'endroit où le paquet est abîmé.
        raise FileInvalidError("le document Word est corrompu ou illisible") from exc


def _read_notes(document: Any) -> dict[tuple[str, str], str]:
    """Notes par (type, id) ; python-docx ne les expose pas."""
    notes: dict[tuple[str, str], str] = {}
    for kind, reltype in (
        ("footnote", RELATIONSHIP_TYPE.FOOTNOTES),
        ("endnote", RELATIONSHIP_TYPE.ENDNOTES),
    ):
        for rel in document.part.rels.values():
            if rel.reltype != reltype or rel.is_external:
                continue
            root = parse_xml(rel.target_part.blob)
            for note in xpath(root, f"./w:{kind}[not(@w:type) or @w:type='normal']"):
                note_id = xpath(note, "string(@w:id)")
                texts = (str(t) for t in xpath(note, ".//w:t/text()"))
                notes[(kind, note_id)] = " ".join("".join(texts).split())
    return notes


def _headers_footers(document: Any) -> list[str]:
    lines: list[str] = []
    for section in document.sections:
        for part in (section.header, section.footer):
            for paragraph in part.paragraphs:
                text = paragraph.text.strip()
                # Chaque section Word répète souvent les mêmes.
                if text and text not in lines:
                    lines.append(text)
    return lines


EXTRACTOR = DocxExtractor()
