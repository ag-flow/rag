from __future__ import annotations

import io
from collections.abc import Callable
from typing import Any

import pytest
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.oxml.parser import parse_xml

from rag.extraction import errors as err
from rag.extraction.contract import SourceFile
from rag.extraction.document import ExtractedDocument
from rag.extraction.markdown import render_document
from rag.extraction.plugins.docx import EXTRACTOR, DocxConfig
from tests.extraction_samples.files import make_docx, make_png, make_zip

_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _extract(build: Callable[[Any], None], **config: Any) -> ExtractedDocument:
    source = SourceFile(name="x.docx", extension=".docx", content=make_docx(build))
    return EXTRACTOR.extract(source, DocxConfig(**config))


def _render(build: Callable[[Any], None], **config: Any) -> str:
    return render_document(_extract(build, **config))


def _append_xml(document: Any, xml: str) -> None:
    document.element.body.insert(0, parse_xml(xml))


def test_headings_lists_and_paragraphs_keep_order_and_structure() -> None:
    def build(d: Any) -> None:
        d.add_heading("Rapport", 0)
        d.add_paragraph("Introduction")
        d.add_heading("Partie", 1)
        d.add_paragraph("un", style="List Bullet")
        d.add_paragraph("deux", style="List Bullet")
        d.add_paragraph("premier", style="List Number")
        d.add_paragraph("second", style="List Number")
        d.add_heading("Détail", 2)
        d.add_paragraph("# pas un titre")

    assert _render(build) == (
        "# Rapport\n\nIntroduction\n\n## Partie\n\n- un\n- deux\n1. premier\n2. second\n\n"
        "### Détail\n\n\\# pas un titre\n"
    )


def test_merged_cells_stay_readable_line_by_line() -> None:
    def build(d: Any) -> None:
        table = d.add_table(3, 3)
        table.cell(0, 0).text = "Pays"
        table.cell(0, 1).merge(table.cell(0, 2)).text = "Ventes"
        table.cell(1, 0).merge(table.cell(2, 0)).text = "France"
        table.cell(1, 1).text = "10"
        table.cell(2, 1).text = "20"

    assert _render(build) == (
        "| Pays | Ventes |  |\n| --- | --- | --- |\n| France | 10 |  |\n| France | 20 |  |\n"
    )


def test_inserted_text_is_kept_and_deleted_text_dropped() -> None:
    xml = (
        f"<w:p {_W}><w:ins><w:r><w:t>ajouté</w:t></w:r></w:ins>"
        "<w:del><w:r><w:delText>retiré</w:delText></w:r></w:del></w:p>"
    )
    assert _render(lambda d: _append_xml(d, xml)) == "ajouté\n"


def test_content_control_and_text_box_are_read_once() -> None:
    box = "<w:txbxContent><w:p><w:r><w:t>encadré</w:t></w:r></w:p></w:txbxContent>"
    xml = (
        f'<w:sdt {_W} xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">'
        "<w:sdtContent><w:p><w:r><w:t>contrôle</w:t></w:r><w:r><mc:AlternateContent>"
        f'<mc:Choice Requires="wps">{box}</mc:Choice><mc:Fallback>{box}</mc:Fallback>'
        "</mc:AlternateContent></w:r></w:p></w:sdtContent></w:sdt>"
    )
    assert _render(lambda d: _append_xml(d, xml)) == "contrôle\n\nencadré\n"


def test_table_of_contents_is_skipped() -> None:
    def build(d: Any) -> None:
        d.styles.add_style("toc 1", 1)
        d.add_paragraph("Partie ........ 3", style="toc 1")
        d.add_paragraph("texte")

    assert _render(build) == "texte\n"


def test_style_named_like_title_is_not_a_title() -> None:
    def build(d: Any) -> None:
        d.styles.add_style("Title Page Text", 1)
        d.add_paragraph("simple texte", style="Title Page Text")

    document = _extract(build)
    assert (document.title, document.sections[0].content) == (None, "simple texte")


def test_circular_style_inheritance_does_not_loop() -> None:
    def build(d: Any) -> None:
        first, second = d.styles.add_style("Un", 1), d.styles.add_style("Deux", 1)
        first.base_style, second.base_style = second, first
        d.add_paragraph("texte", style="Un")

    assert _render(build) == "texte\n"


def _with_footnote(d: Any) -> None:
    from docx.opc.constants import RELATIONSHIP_TYPE
    from docx.opc.packuri import PackURI
    from docx.opc.part import Part

    blob = (
        f'<w:footnotes {_W}><w:footnote w:id="0" w:type="separator"/>'
        '<w:footnote w:id="2"><w:p><w:r><w:t>précision</w:t></w:r></w:p></w:footnote>'
        "</w:footnotes>"
    ).encode()
    content_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"
    part = Part(PackURI("/word/footnotes.xml"), content_type, blob, d.part.package)
    d.part.relate_to(part, RELATIONSHIP_TYPE.FOOTNOTES)
    reference = OxmlElement("w:footnoteReference")
    reference.set(qn("w:id"), "2")
    d.add_paragraph("phrase").add_run()._r.append(reference)


def test_footnote_follows_its_section_unless_disabled() -> None:
    assert _render(_with_footnote) == "phrase[^2]\n\n[^2]: précision\n"
    assert _render(_with_footnote, include_notes=False) == "phrase\n"


def test_headers_are_optional_and_not_repeated() -> None:
    def build(d: Any) -> None:
        d.add_paragraph("texte")
        d.sections[0].header.paragraphs[0].text = "Confidentiel"
        d.sections[0].footer.paragraphs[0].text = "Confidentiel"

    assert "Confidentiel" not in _render(build)
    assert _render(build, include_headers_footers=True).count("Confidentiel") == 1


def test_images_are_signalled_not_read() -> None:
    def build(d: Any) -> None:
        d.add_paragraph("texte")
        d.add_picture(io.BytesIO(make_png()))

    assert [n.code for n in _extract(build).notices] == ["visuals_ignored"]


def test_document_reduced_to_its_title_is_indexable() -> None:
    assert _render(lambda d: d.add_heading("Seul", 0)) == "# Seul\n"


def test_empty_document_is_refused() -> None:
    with pytest.raises(err.NoExtractableTextError):
        _extract(lambda d: d.add_paragraph("  "))


def test_corrupted_package_is_refused() -> None:
    source = SourceFile("x.docx", ".docx", make_zip({"word/document.xml": b"<pas du xml"}))
    with pytest.raises(err.FileInvalidError):
        EXTRACTOR.extract(source, DocxConfig())
