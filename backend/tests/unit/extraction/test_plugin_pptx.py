from __future__ import annotations

import io
from collections.abc import Callable
from typing import Any

import pytest
from pptx.chart.data import CategoryChartData, XyChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.opc.package import Part
from pptx.opc.packuri import PackURI
from pptx.oxml import parse_xml
from pptx.util import Inches

from rag.extraction import errors as err
from rag.extraction.contract import SourceFile
from rag.extraction.document import ExtractedDocument
from rag.extraction.markdown import render_document
from rag.extraction.plugins.pptx import EXTRACTOR, PptxConfig
from tests.extraction_samples.files import make_png, make_pptx, make_zip

_BOX = (Inches(1), Inches(1), Inches(3), Inches(2))


def _extract(build: Callable[[Any], None], **config: Any) -> ExtractedDocument:
    source = SourceFile(name="x.pptx", extension=".pptx", content=make_pptx(build))
    return EXTRACTOR.extract(source, PptxConfig(**config))


def _render(build: Callable[[Any], None], **config: Any) -> str:
    return render_document(_extract(build, **config))


def _titled(p: Any, title: str) -> Any:
    slide = p.slides.add_slide(p.slide_layouts[5])
    slide.shapes.title.text = title
    return slide


def _blank(p: Any) -> Any:
    return p.slides.add_slide(p.slide_layouts[6])


def test_slide_keeps_title_bullets_and_levels() -> None:
    def build(p: Any) -> None:
        slide = p.slides.add_slide(p.slide_layouts[1])
        slide.shapes.title.text = "Plan"
        frame = slide.placeholders[1].text_frame
        frame.text = "un"
        nested = frame.add_paragraph()
        nested.text, nested.level = "détail", 1

    assert _render(build) == "# Slide 1 — Plan\n\n- un\n    - détail\n"


def test_empty_slides_are_skipped_but_numbers_stay_real() -> None:
    def build(p: Any) -> None:
        _blank(p)
        _blank(p).shapes.add_textbox(*_BOX).text_frame.text = "libre"

    assert _render(build) == "# Slide 2\n\nlibre\n"


def test_grouped_shapes_and_merged_table_cells_are_read() -> None:
    def build(p: Any) -> None:
        slide = _titled(p, "T")
        slide.shapes.add_group_shape().shapes.add_textbox(*_BOX).text_frame.text = "groupé"
        table = slide.shapes.add_table(2, 2, *_BOX).table
        table.cell(0, 0).merge(table.cell(0, 1))
        table.cell(0, 0).text = "large"
        table.cell(1, 1).text = "z"

    assert _render(build) == ("# Slide 1 — T\n\ngroupé\n\n| large |  |\n| --- | --- |\n|  | z |\n")


def test_chart_values_become_a_table() -> None:
    def build(p: Any) -> None:
        data = CategoryChartData()
        data.categories = ["T1", "T2"]
        data.add_series("CA", (1.5, None))
        chart = _titled(p, "V").shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, *_BOX, data).chart
        chart.has_title = True
        chart.chart_title.text_frame.text = "Ventes"

    assert _render(build) == (
        "# Slide 1 — V\n\nVentes\n\n|  | CA |\n| --- | --- |\n| T1 | 1.5 |\n| T2 |  |\n"
    )


def test_unreadable_visuals_are_signalled_with_their_slide() -> None:
    def build(p: Any) -> None:
        _titled(p, "texte")
        data = XyChartData()
        data.add_series("nuage").add_data_point(1, 2)
        _titled(p, "nuage").shapes.add_chart(XL_CHART_TYPE.XY_SCATTER, *_BOX, data)
        _titled(p, "photo").shapes.add_picture(io.BytesIO(make_png()), 0, 0)

    notice = _extract(build).notices[0]
    assert (notice.code, notice.locations) == ("visuals_ignored", (2, 3))


def test_smartart_text_is_read() -> None:
    a = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
    dgm = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

    def build(p: Any) -> None:
        slide = _titled(p, "S")
        blob = f"<d {a}><a:p><a:r><a:t>étape</a:t></a:r></a:p><a:p/></d>".encode()
        uri = PackURI("/ppt/diagrams/data1.xml")
        part = Part(uri, "application/xml", slide.part.package, blob)
        rel_id = slide.part.relate_to(part, f"{rel}/diagramData")
        frame = parse_xml(
            f'<p:graphicFrame {a} xmlns:p="http://schemas.openxmlformats.org/presentationml/'
            '2006/main"><p:nvGraphicFramePr><p:cNvPr id="9" name="d"/><p:cNvGraphicFramePr/>'
            '<p:nvPr/></p:nvGraphicFramePr><p:xfrm><a:off x="0" y="0"/><a:ext cx="1" cy="1"/>'
            f'</p:xfrm><a:graphic><a:graphicData uri="{dgm}"><dgm:relIds xmlns:dgm="{dgm}" '
            f'xmlns:r="{rel}" r:dm="{rel_id}"/></a:graphicData></a:graphic></p:graphicFrame>'
        )
        slide.shapes._spTree.append(frame)

    assert _render(build) == "# Slide 1 — S\n\n- étape\n"


def _with_notes(p: Any) -> None:
    _titled(p, "T").notes_slide.notes_text_frame.text = "à dire"


def _with_hidden(p: Any) -> None:
    _titled(p, "Visible")
    _titled(p, "Cachée").element.set("show", "0")


def test_notes_and_hidden_slides_follow_the_strategy() -> None:
    assert "Notes :\n\nà dire" in _render(_with_notes)
    assert "à dire" not in _render(_with_notes, include_notes=False)
    assert _extract(_with_hidden).sections[1].metadata == {"hidden": True}
    assert "Cachée" not in _render(_with_hidden, include_hidden_slides=False)


def test_presentation_without_text_is_refused() -> None:
    with pytest.raises(err.NoExtractableTextError):
        _extract(_blank)


def test_corrupted_package_is_refused() -> None:
    source = SourceFile("x.pptx", ".pptx", make_zip({"ppt/presentation.xml": b"<non"}))
    with pytest.raises(err.FileInvalidError):
        EXTRACTOR.extract(source, PptxConfig())
