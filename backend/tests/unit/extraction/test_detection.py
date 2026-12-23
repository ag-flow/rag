from __future__ import annotations

import pytest

from rag.extraction import detection
from rag.extraction import errors as err
from rag.extraction.detection import verify_content
from tests.extraction_samples.files import (
    make_docx,
    make_jpeg,
    make_pdf,
    make_png,
    make_pptx,
    make_zip,
    pdf_text,
)

DOCX = make_docx(lambda d: d.add_paragraph("x"))
PPTX = make_pptx(lambda p: p.slides.add_slide(p.slide_layouts[6]))
OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600


@pytest.mark.parametrize(
    ("extension", "content"),
    [
        (".docx", DOCX),
        (".pptx", PPTX),
        (".pdf", make_pdf([pdf_text("x")])),
        (".pdf", b"\n\n%PDF-1.4"),
        (".png", make_png()),
        (".jpg", make_jpeg()),
        (".jpeg", make_jpeg()),
    ],
)
def test_genuine_content_is_accepted(extension: str, content: bytes) -> None:
    verify_content(extension, content)


@pytest.mark.parametrize(
    ("extension", "content", "expected"),
    [
        (".docx", PPTX, err.FileTypeMismatchError),
        (".pptx", DOCX, err.FileTypeMismatchError),
        (".docx", make_zip({"a.txt": b"x"}), err.FileTypeMismatchError),
        (".docx", b"du texte", err.FileTypeMismatchError),
        (".docx", OLE, err.FileTypeMismatchError),
        (".docx", OLE + "EncryptedPackage".encode("utf-16-le"), err.FileProtectedError),
        (".docx", DOCX[: len(DOCX) // 2], err.FileInvalidError),
        (".pdf", DOCX, err.FileTypeMismatchError),
        (".png", make_jpeg(), err.FileTypeMismatchError),
        (".jpg", make_png(), err.FileTypeMismatchError),
        (".pdf", b"", err.FileEmptyError),
        (".exe", b"MZ", err.UnsupportedFormatError),
    ],
)
def test_deceptive_content_is_refused(
    extension: str, content: bytes, expected: type[err.ExtractionError]
) -> None:
    with pytest.raises(expected):
        verify_content(extension, content)


def test_archive_bomb_is_refused_on_declared_size(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(detection, "MAX_ARCHIVE_UNCOMPRESSED_BYTES", 1_000_000)
    bomb = make_zip({"word/document.xml": b"0" * 1_000_001})
    assert len(bomb) < 10_000
    with pytest.raises(err.ArchiveLimitError):
        verify_content(".docx", bomb)


def test_archive_with_too_many_entries_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(detection, "MAX_ARCHIVE_ENTRIES", 3)
    entries = {"word/document.xml": b"x", **{f"{i}": b"" for i in range(3)}}
    with pytest.raises(err.ArchiveLimitError):
        verify_content(".docx", make_zip(entries))


def test_oversized_central_directory_is_refused_before_zipfile(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _forbidden(*_: object) -> None:
        raise AssertionError("zipfile ne doit pas charger ce répertoire")

    monkeypatch.setattr(detection.zipfile, "ZipFile", _forbidden)
    end = DOCX.rfind(b"PK\x05\x06")
    huge = DOCX[: end + 12] + (2**31).to_bytes(4, "little") + DOCX[end + 16 :]
    zip64 = DOCX[:end] + b"PK\x06\x07" + b"\x00" * 16 + DOCX[end:]
    for content in (huge, zip64):
        with pytest.raises(err.ArchiveLimitError):
            verify_content(".docx", content)
