"""Lecture du corps d'un document Word, dans l'ordre du document.

Le XML est parcouru directement : l'API de python-docx saute le contenu des
contrôles, des insertions en révision et des zones de texte.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from docx.oxml.ns import qn

from rag.extraction.document import ExtractedSection
from rag.extraction.markdown import escape_text, render_table
from rag.extraction.plugins._docx_styles import ListItem, StyleIndex, xpath

_CONTAINERS = {qn("w:sdt"), qn("w:sdtContent"), qn("w:ins"), qn("w:customXml"), qn("w:smartTag")}
_LINE_BREAKS = {qn("w:br"), qn("w:cr")}
_NOTE_REFERENCES = {
    qn("w:footnoteReference"): ("footnote", ""),
    qn("w:endnoteReference"): ("endnote", "e"),
}
# Zones lues à part (textes flottants) ou qui doublent leur voisine (Fallback).
_SKIPPED = {
    qn("w:txbxContent"),
    "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback",
    qn("w:del"),
    qn("w:pPr"),
    qn("w:rPr"),
}
_TEXT = {qn("w:t"), qn("m:t")}
_LIST_INDENT = "    "


class BodyReader:
    """Accumule des sections : une par titre, plus le texte qui précède le premier."""

    def __init__(self, styles: StyleIndex, notes: Mapping[tuple[str, str], str]) -> None:
        self._styles = styles
        self._notes = notes
        self._heading: tuple[str | None, int] = (None, 1)
        self._blocks: list[str] = []
        self._pending_notes: list[str] = []
        self._counters: dict[tuple[str, int], int] = {}
        self._in_list = False
        self.title: str | None = None
        self.sections: list[ExtractedSection] = []

    def read(self, body: Any) -> None:
        self._read_blocks(body)
        self._flush()

    def add_section(self, title: str, lines: Sequence[str]) -> None:
        if lines:
            content = "\n\n".join(escape_text(line) for line in lines)
            self.sections.append(ExtractedSection(kind="section", title=title, content=content))

    def title_as_section(self) -> list[ExtractedSection]:
        """Document réduit à son titre : c'est alors son seul contenu."""
        return [ExtractedSection(kind="section", title=self.title)]

    def _read_blocks(self, container: Any) -> None:
        for element in container:
            if element.tag == qn("w:p"):
                self._read_paragraph(element)
            elif element.tag == qn("w:tbl"):
                self._add_block(render_table(self._table_rows(element)))
            elif element.tag in _CONTAINERS:
                self._read_blocks(element)

    def _read_paragraph(self, paragraph: Any) -> None:
        if self._styles.is_table_of_contents(paragraph):
            return
        text = self._text(paragraph).strip()
        if text:
            self._place(paragraph, text)
        for box in _outer_text_boxes(paragraph):
            self._read_blocks(box)

    def _place(self, paragraph: Any, text: str) -> None:
        level = self._styles.heading_level(paragraph)
        if level is not None:
            self._open_section(text, level)
        elif self._styles.is_title(paragraph):
            if self.title is None and not self.sections and not self._blocks:
                self.title = " ".join(text.split())
            else:
                self._open_section(text, 1)
        else:
            item = self._styles.list_item(paragraph)
            if item is None:
                self._add_block(escape_text(text))
            else:
                self._add_list_item(item, text)

    def _open_section(self, title: str, level: int) -> None:
        self._flush()
        self._heading = (title, level)

    def _flush(self) -> None:
        blocks = [*self._blocks, *self._pending_notes]
        title, level = self._heading
        if title or blocks:
            self.sections.append(
                ExtractedSection(
                    kind="section", title=title, level=level, content="\n\n".join(blocks)
                )
            )
        self._heading, self._blocks, self._pending_notes = (None, 1), [], []
        self._in_list = False

    def _add_block(self, text: str) -> None:
        if text:
            self._blocks.append(text)
            self._in_list = False

    def _add_list_item(self, item: ListItem, text: str) -> None:
        marker = f"{self._next_number(item)}." if item.ordered else "-"
        # Un retour à la ligne dans une puce la couperait en deux blocs.
        line = f"{_LIST_INDENT * item.depth}{marker} {' '.join(text.split())}"
        if self._in_list:
            self._blocks[-1] += f"\n{line}"
        else:
            self._blocks.append(line)
        self._in_list = True

    def _next_number(self, item: ListItem) -> int:
        for list_id, depth in list(self._counters):
            if list_id == item.list_id and depth > item.depth:
                del self._counters[(list_id, depth)]
        key = (item.list_id, item.depth)
        self._counters[key] = self._counters.get(key, 0) + 1
        return self._counters[key]

    def _text(self, element: Any) -> str:
        return "".join(self._text_parts(element))

    def _text_parts(self, element: Any) -> Iterator[str]:
        for child in element:
            if child.tag in _SKIPPED:
                continue
            if child.tag in _TEXT:
                yield child.text or ""
            elif child.tag == qn("w:tab"):
                yield "\t"
            elif child.tag in _LINE_BREAKS:
                yield "\n"
            elif child.tag == qn("w:noBreakHyphen"):
                yield "-"
            elif child.tag in _NOTE_REFERENCES:
                yield self._note_marker(child)
            else:
                yield from self._text_parts(child)

    def _note_marker(self, reference: Any) -> str:
        kind, prefix = _NOTE_REFERENCES[reference.tag]
        note_id = reference.get(qn("w:id"))
        text = self._notes.get((kind, note_id))
        if not text:
            return ""
        marker = f"[^{prefix}{note_id}]"
        self._pending_notes.append(f"{marker}: {text}")
        return marker

    def _table_rows(self, table: Any) -> list[list[str]]:
        """Cellules dépliées : une fusion verticale répète sa valeur, une fusion
        horizontale l'écrit une fois, pour que chaque ligne se lise seule."""
        rows: list[list[str]] = []
        above: list[str] = []
        for row in xpath(table, "./w:tr | ./w:sdt/w:sdtContent/w:tr"):
            before = xpath(row, "string(./w:trPr/w:gridBefore/@w:val)")
            cells = [""] * (int(before) if before.isdigit() else 0)
            for cell in xpath(row, "./w:tc | ./w:sdt/w:sdtContent/w:tc"):
                merged = cell.vMerge == "continue" and len(cells) < len(above)
                text = above[len(cells)] if merged else self._cell_text(cell)
                cells += [text] + [""] * (cell.grid_span - 1)
            rows.append(cells)
            above = cells
        return rows

    def _cell_text(self, cell: Any) -> str:
        return "\n".join(self._text(paragraph) for paragraph in xpath(cell, ".//w:p"))


def _outer_text_boxes(paragraph: Any) -> list[Any]:
    """Zones de texte du paragraphe, sans la copie de compatibilité ni les imbriquées."""
    boxes: list[Any] = xpath(paragraph, ".//w:txbxContent")
    fallback = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
    return [
        box
        for box in boxes
        if not any(
            ancestor.tag == fallback or ancestor.tag == qn("w:txbxContent")
            for ancestor in _ancestors_until(box, paragraph)
        )
    ]


def _ancestors_until(element: Any, stop: Any) -> Iterator[Any]:
    for ancestor in element.iterancestors():
        if ancestor is stop:
            return
        yield ancestor
