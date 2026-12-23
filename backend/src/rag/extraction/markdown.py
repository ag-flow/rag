"""Markdown produit par l'extraction : briques des plugins et rendu final."""

from __future__ import annotations

import re
from collections.abc import Sequence

from rag.extraction.document import ExtractedDocument, ExtractedSection

_MAX_HEADING = 6
# Débuts de ligne que les chunkers liraient comme une structure : titre, bloc de
# code, soulignement de titre ou séparateur. Les puces restent telles quelles,
# elles se lisent bien et ne coupent pas de section.
_STRUCTURAL_LINE = re.compile(r"^(\s*)(#{1,6}(?=\s|$)|```|~~~|(?:=+|-+|\*{3,}|_{3,})(?=\s*$))")
_NUMBERED_LABELS = {"page": "Page", "slide": "Slide"}


def escape_text(text: str) -> str:
    """Neutralise le texte source qui passerait pour une structure Markdown."""
    return "\n".join(_STRUCTURAL_LINE.sub(r"\1\\\2", line) for line in text.split("\n"))


def render_table(rows: Sequence[Sequence[str]]) -> str:
    """Tableau Markdown ; la première ligne sert d'en-tête, comme le format l'impose."""
    filled = [row for row in rows if any(cell.strip() for cell in row)]
    if not filled:
        return ""
    width = max(len(row) for row in filled)
    lines = [_table_row(row, width) for row in filled]
    return "\n".join([lines[0], "|" + " --- |" * width, *lines[1:]])


def _table_row(row: Sequence[str], width: int) -> str:
    cells = [_table_cell(cell) for cell in row] + [""] * (width - len(row))
    return "| " + " | ".join(cells) + " |"


def _table_cell(text: str) -> str:
    lines = (" ".join(line.split()) for line in text.splitlines())
    return "<br>".join(line for line in lines if line).replace("|", "\\|")


def render_document(document: ExtractedDocument) -> str:
    """Rendu déterministe : même document, même chaîne, donc même empreinte."""
    blocks = [f"# {document.title}"] if document.title else []
    offset = 1 if document.title else 0
    for section in document.sections:
        heading = _heading(section)
        if heading:
            level = min(_MAX_HEADING, section.level + offset)
            blocks.append(f"{'#' * level} {heading}")
        if section.content.strip():
            blocks.append(section.content)
    return "\n\n".join(blocks) + "\n" if blocks else ""


def _heading(section: ExtractedSection) -> str | None:
    if section.number is None:
        return section.title
    label = f"{_NUMBERED_LABELS[section.kind]} {section.number}"
    return f"{label} — {section.title}" if section.title else label
