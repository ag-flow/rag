"""Extracteur PowerPoint (.pptx) : une section par diapositive."""

from __future__ import annotations

import io
from collections.abc import Iterator
from typing import Any, cast

import pptx
from lxml import etree
from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.oxml.ns import qn

from rag.extraction.contract import ExtractorConfig, ExtractorManifest, SourceFile
from rag.extraction.document import ExtractedDocument, ExtractedSection, ExtractionNotice
from rag.extraction.errors import FileInvalidError, NoExtractableTextError
from rag.extraction.markdown import escape_text, render_table

_LIST_INDENT = "    "
_BODY_PLACEHOLDERS = {PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT}
# Répétés à l'identique sur chaque diapositive, ou déjà portés par la section.
_IGNORED_PLACEHOLDERS = {
    PP_PLACEHOLDER.FOOTER,
    PP_PLACEHOLDER.DATE,
    PP_PLACEHOLDER.SLIDE_NUMBER,
}
_DIAGRAM_URI = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
_DIAGRAM_DATA_ATTRIBUTE = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}dm"


class PptxConfig(ExtractorConfig):
    include_notes: bool = True
    include_hidden_slides: bool = True


class PptxExtractor:
    manifest = ExtractorManifest(
        slug="pptx",
        label="PowerPoint (.pptx)",
        version="1.0.0",
        extensions=frozenset({".pptx"}),
        mime_types=frozenset(
            {"application/vnd.openxmlformats-officedocument.presentationml.presentation"}
        ),
        capabilities=frozenset({"slides", "tables", "notes", "charts"}),
        config_model=PptxConfig,
    )

    def extract(self, source: SourceFile, config: ExtractorConfig) -> ExtractedDocument:
        config = cast(PptxConfig, config)
        presentation = _open(source.content)
        sections: list[ExtractedSection] = []
        with_visuals: list[int] = []
        for number, slide in enumerate(presentation.slides, start=1):
            hidden = slide.element.get("show") == "0"
            if hidden and not config.include_hidden_slides:
                continue
            reader = _SlideReader(slide)
            section = reader.read(number, hidden=hidden, notes=config.include_notes)
            if section is not None:
                sections.append(section)
            if reader.has_unread_visual:
                with_visuals.append(number)
        if not sections:
            raise NoExtractableTextError("la présentation ne contient aucun texte")
        notice = ExtractionNotice(code="visuals_ignored", locations=tuple(with_visuals))
        return ExtractedDocument(
            source_format="pptx",
            extractor_slug=self.manifest.slug,
            extractor_version=self.manifest.version,
            metadata={
                "file_title": presentation.core_properties.title or None,
                "slide_count": len(presentation.slides),
            },
            notices=(notice,) if with_visuals else (),
            sections=tuple(sections),
        )

    def healthcheck(self) -> None:
        pptx.Presentation()


def _open(content: bytes) -> Any:
    try:
        return pptx.Presentation(io.BytesIO(content))
    except MemoryError:
        raise
    except Exception as exc:
        # Comme python-docx : l'exception dépend de l'endroit où le paquet est abîmé.
        raise FileInvalidError("la présentation est corrompue ou illisible") from exc


class _SlideReader:
    def __init__(self, slide: Any) -> None:
        self._slide = slide
        self.has_unread_visual = slide.element.find(f".//{qn('p:pic')}") is not None

    def read(self, number: int, *, hidden: bool, notes: bool) -> ExtractedSection | None:
        title_shape = self._slide.shapes.title
        title = title_shape.text_frame.text.strip() if title_shape is not None else ""
        blocks = self._body(title_shape.shape_id if title_shape is not None else None)
        if notes:
            blocks += self._notes()
        if not title and not blocks:
            return None
        return ExtractedSection(
            kind="slide",
            number=number,
            title=title,
            content="\n\n".join(blocks),
            metadata={"hidden": True} if hidden else {},
        )

    def _body(self, title_id: int | None) -> list[str]:
        # Ordre de l'arbre des formes : c'est celui du volet « Ordre de lecture » de
        # PowerPoint. Trier par position mélangerait les colonnes d'une diapositive.
        blocks = (
            block
            for shape in _flatten(self._slide.shapes)
            if shape.shape_id != title_id
            for block in self._read_shape(shape)
        )
        return [block for block in blocks if block]

    def _notes(self) -> list[str]:
        # Le test évite un effet de bord : lire `notes_slide` la crée si elle manque.
        if not self._slide.has_notes_slide:
            return []
        frame = self._slide.notes_slide.notes_text_frame
        text = frame.text.strip() if frame is not None else ""
        return [f"Notes :\n\n{escape_text(text)}"] if text else []

    def _read_shape(self, shape: Any) -> Iterator[str]:
        if shape.is_placeholder and shape.placeholder_format.type in _IGNORED_PLACEHOLDERS:
            return
        if getattr(shape, "has_table", False):
            yield render_table([[_cell_text(c) for c in row.cells] for row in shape.table.rows])
        elif getattr(shape, "has_chart", False):
            yield from self._read_chart(shape.chart)
        elif shape.has_text_frame:
            yield _read_text(shape)
        else:
            yield _read_diagram(shape)

    def _read_chart(self, chart: Any) -> Iterator[str]:
        if chart.has_title and chart.chart_title.has_text_frame:
            yield escape_text(chart.chart_title.text_frame.text.strip())
        try:
            tables = [_chart_table(plot) for plot in chart.plots]
        except (AttributeError, KeyError, NotImplementedError, ValueError):
            # Type de graphique que python-pptx ne sait pas lire : signalé comme une
            # image, sans perdre le reste de la présentation.
            self.has_unread_visual = True
            return
        yield from tables


def _flatten(shapes: Any) -> Iterator[Any]:
    for shape in shapes:
        if shape.element.tag == qn("p:grpSp"):
            yield from _flatten(shape.shapes)
        else:
            yield shape


def _cell_text(cell: Any) -> str:
    return "" if cell.is_spanned else cell.text_frame.text


def _read_text(shape: Any) -> str:
    paragraphs = [p for p in shape.text_frame.paragraphs if p.text.strip()]
    is_body = shape.is_placeholder and shape.placeholder_format.type in _BODY_PLACEHOLDERS
    # Les puces sont héritées du masque : dans un corps de diapositive, plusieurs
    # paragraphes sont une liste ; ailleurs, seul un retrait l'indique.
    as_list = (is_body and len(paragraphs) > 1) or any(p.level for p in paragraphs)
    if not as_list:
        return "\n\n".join(escape_text(p.text.strip()) for p in paragraphs)
    return "\n".join(f"{_LIST_INDENT * p.level}- {' '.join(p.text.split())}" for p in paragraphs)


def _chart_table(plot: Any) -> str:
    series = list(plot.series)
    columns = [list(s.values) for s in series]
    rows = [
        [str(category), *(_format_value(column, i) for column in columns)]
        for i, category in enumerate(plot.categories)
    ]
    if not rows:
        raise ValueError("graphique sans catégories")  # nuages de points, bulles
    return render_table([["", *(s.name or "" for s in series)], *rows])


def _format_value(column: list[Any], index: int) -> str:
    value = column[index] if index < len(column) else None
    return "" if value is None else f"{value:.15g}"


def _read_diagram(shape: Any) -> str:
    """Texte d'un SmartArt, rangé dans une partie séparée du fichier."""
    ids = shape.element.find(f".//{{{_DIAGRAM_URI}}}relIds")
    data_id = ids.get(_DIAGRAM_DATA_ATTRIBUTE) if ids is not None else None
    if data_id is None or data_id not in shape.part.rels:
        return ""
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    root = etree.fromstring(shape.part.related_part(data_id).blob, parser)
    lines = []
    for paragraph in root.iter(qn("a:p")):
        text = " ".join("".join(t.text or "" for t in paragraph.iter(qn("a:t"))).split())
        if text:
            lines.append(f"- {text}")
    return "\n".join(lines)


EXTRACTOR = PptxExtractor()
