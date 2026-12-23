"""Sens des styles et des numérotations Word."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from docx.enum.style import WD_STYLE_TYPE
from docx.oxml.ns import nsmap, qn
from lxml import etree

_HEADING_NAME = re.compile(r"heading ([1-9])", re.IGNORECASE)
_TITLE_NAME = re.compile(r"title", re.IGNORECASE)
_TOC_NAME = re.compile(r"toc (?:[1-9]|heading)", re.IGNORECASE)
_BODY_OUTLINE_LEVEL = 9
_MAX_LEVEL = 6
_MAX_LIST_DEPTH = 8


@lru_cache(maxsize=64)
def _compiled(expression: str) -> Any:
    return etree.XPath(expression, namespaces=nsmap)


def xpath(element: Any, expression: str) -> Any:
    """XPath utilisable sur tout élément : python-docx n'équipe que ceux qu'il connaît."""
    return _compiled(expression)(element)


@dataclass(frozen=True)
class ListItem:
    list_id: str
    depth: int
    ordered: bool


class StyleIndex:
    """Résout titre, liste et rôle d'un paragraphe en suivant l'héritage des styles."""

    def __init__(self, document: Any) -> None:
        self._styles = {s.style_id: s for s in document.styles if s.type == WD_STYLE_TYPE.PARAGRAPH}
        self._formats = _numbering_formats(document)

    def heading_level(self, paragraph: Any) -> int | None:
        for element, name in self._chain(paragraph):
            outline = xpath(element, "string(./w:pPr/w:outlineLvl/@w:val)")
            if outline.isdigit():
                level = int(outline)
                return min(level + 1, _MAX_LEVEL) if level < _BODY_OUTLINE_LEVEL else None
            match = _HEADING_NAME.fullmatch(name)
            if match:
                return min(int(match.group(1)), _MAX_LEVEL)
        return None

    def is_title(self, paragraph: Any) -> bool:
        return self._has_style(paragraph, _TITLE_NAME)

    def is_table_of_contents(self, paragraph: Any) -> bool:
        return self._has_style(paragraph, _TOC_NAME)

    def list_item(self, paragraph: Any) -> ListItem | None:
        list_id, depth = "", ""
        for element, _ in self._chain(paragraph):
            list_id = list_id or xpath(element, "string(./w:pPr/w:numPr/w:numId/@w:val)")
            depth = depth or xpath(element, "string(./w:pPr/w:numPr/w:ilvl/@w:val)")
        # numId 0 retire explicitement un paragraphe de la liste de son style.
        if not list_id or list_id == "0":
            return None
        level = min(int(depth), _MAX_LIST_DEPTH) if depth.isdigit() else 0
        number_format = self._formats.get((list_id, level), "bullet")
        return ListItem(list_id, level, number_format not in ("bullet", "none"))

    def _has_style(self, paragraph: Any, name_pattern: re.Pattern[str]) -> bool:
        """Vrai si le style, ou un de ses ancêtres, porte ce nom intégré de Word."""
        return any(name_pattern.fullmatch(name) for _, name in self._chain(paragraph))

    def _chain(self, paragraph: Any) -> list[tuple[Any, str]]:
        """Paragraphe puis ses styles, du plus proche au plus lointain."""
        style_id = xpath(paragraph, "string(./w:pPr/w:pStyle/@w:val)")
        chain = [(paragraph, "")]
        seen: set[str] = set()
        # `seen` : un fichier abîmé peut déclarer un héritage circulaire.
        while style_id in self._styles and style_id not in seen:
            seen.add(style_id)
            style = self._styles[style_id]
            chain.append((style.element, style.name or ""))
            style_id = xpath(style.element, "string(./w:basedOn/@w:val)")
        return chain


def _numbering_formats(document: Any) -> dict[tuple[str, int], str]:
    try:
        root = document.part.numbering_part.element
    except (KeyError, NotImplementedError):
        return {}
    abstract = {
        node.get(qn("w:abstractNumId")): {
            int(level.get(qn("w:ilvl"))): xpath(level, "string(./w:numFmt/@w:val)")
            for level in xpath(node, "./w:lvl")
        }
        for node in xpath(root, "./w:abstractNum")
    }
    formats: dict[tuple[str, int], str] = {}
    for num in xpath(root, "./w:num"):
        abstract_id = xpath(num, "string(./w:abstractNumId/@w:val)")
        for level, number_format in abstract.get(abstract_id, {}).items():
            formats[(num.get(qn("w:numId")), level)] = number_format
    return formats
