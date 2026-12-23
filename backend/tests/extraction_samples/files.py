"""Fabrique de fichiers d'essai : rien de binaire à versionner ni à deviner."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Callable, Sequence
from typing import Any

import docx
import pptx
from PIL import Image


def make_png(size: tuple[int, int] = (40, 30)) -> bytes:
    return _image(size, "PNG")


def make_jpeg(size: tuple[int, int] = (40, 30), exif: Image.Exif | None = None) -> bytes:
    return _image(size, "JPEG", exif=exif or Image.Exif())


def _image(size: tuple[int, int], image_format: str, **options: Any) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, "red").save(buffer, image_format, **options)
    return buffer.getvalue()


def make_docx(build: Callable[[Any], None]) -> bytes:
    document = docx.Document()
    build(document)
    return save(document)


def make_pptx(build: Callable[[Any], None]) -> bytes:
    presentation = pptx.Presentation()
    build(presentation)
    return save(presentation)


def save(document: Any) -> bytes:
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def make_zip(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    return buffer.getvalue()


# Une page couverte par une image de 1 pixel, comme la rend un scanner.
SCANNED = "q 612 0 0 792 0 0 cm /Im1 Do Q"


def pdf_text(*lines: str) -> str:
    """Instructions de page qui écrivent chaque ligne sous la précédente."""
    shown = " ".join(f"({line}) Tj 0 -20 Td" for line in lines)
    return f"BT /F1 12 Tf 72 700 Td {shown} ET"


def make_pdf(pages: Sequence[str], *, trailer: str = "") -> bytes:
    """PDF minimal ; chaque page est donnée par ses instructions de dessin."""
    kids = " ".join(f"{5 + 2 * i} 0 R" for i in range(len(pages)))
    image = "<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /BitsPerComponent 8 "
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        image + "/ColorSpace /DeviceGray /Length 1 >>\nstream\nA\nendstream",
    ]
    for i, content in enumerate(pages):
        objects.append(
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Contents {6 + 2 * i} 0 R "
            "/Resources << /Font << /F1 3 0 R >> /XObject << /Im1 4 0 R >> >> >>"
        )
        objects.append(f"<< /Length {len(content)} >>\nstream\n{content}\nendstream")
    body, offsets = "%PDF-1.4\n", []
    for number, text in enumerate(objects, start=1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n{text}\nendobj\n"
    table = "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    size = len(objects) + 1
    return (
        f"{body}xref\n0 {size}\n0000000000 65535 f \n{table}"
        f"trailer\n<< /Size {size} /Root 1 0 R {trailer} >>\nstartxref\n{len(body)}\n%%EOF\n"
    ).encode("latin-1")
