from __future__ import annotations

import pytest

from rag.extraction.document import ExtractedDocument, ExtractedSection
from rag.extraction.markdown import escape_text, render_document, render_table


def _render(*sections: ExtractedSection, title: str | None = None) -> str:
    return render_document(
        ExtractedDocument(
            title=title,
            source_format="docx",
            extractor_slug="docx",
            extractor_version="1.0.0",
            sections=sections,
        )
    )


@pytest.mark.parametrize(
    "line", ["# faux titre", "```", "~~~python", "===", "---", "***", "  ## x"]
)
def test_escape_text_neutralises_structural_lines(line: str) -> None:
    assert "\\" in escape_text(line)


@pytest.mark.parametrize("line", ["#hashtag", "- puce", "a - b", "a # b", "-5 degrés"])
def test_escape_text_leaves_ordinary_lines(line: str) -> None:
    assert escape_text(line) == line


def test_render_table_pads_rows_and_escapes_cells() -> None:
    assert render_table([["a|b", "c"], ["", " "], ["ligne 1\nligne 2"]]) == (
        "| a\\|b | c |\n| --- | --- |\n| ligne 1<br>ligne 2 |  |"
    )
    assert render_table([["", " "]]) == ""


def test_render_document_shifts_levels_under_title() -> None:
    sections = (
        ExtractedSection(kind="section", content="intro"),
        ExtractedSection(kind="section", title="Un", level=1, content="x"),
        ExtractedSection(kind="section", title="Fond", level=6),
    )
    assert _render(*sections, title="Doc") == "# Doc\n\nintro\n\n## Un\n\nx\n\n###### Fond\n"
    assert _render(*sections).startswith("intro\n\n# Un\n")


def test_render_document_keeps_page_and_slide_numbers() -> None:
    assert _render(ExtractedSection(kind="page", number=4, content="x")) == "# Page 4\n\nx\n"
    assert _render(ExtractedSection(kind="slide", number=2, title="T")) == "# Slide 2 — T\n"
