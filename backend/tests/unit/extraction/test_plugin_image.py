from __future__ import annotations

import pytest
from PIL import ExifTags, Image

from rag.extraction import errors as err
from rag.extraction.contract import SourceFile
from rag.extraction.document import ExtractedDocument
from rag.extraction.markdown import render_document
from rag.extraction.plugins.image import EXTRACTOR, ImageConfig
from tests.extraction_samples.files import make_jpeg, make_png


def _extract(content: bytes) -> ExtractedDocument:
    return EXTRACTOR.extract(SourceFile("facture-secrete.png", ".png", content), ImageConfig())


def test_image_yields_metadata_and_no_text() -> None:
    document = _extract(make_png())
    assert (document.textual, document.sections, render_document(document)) == (False, (), "")
    assert document.metadata == {
        "format": "png",
        "width": 40,
        "height": 30,
        "color_mode": "RGB",
        "orientation": None,
    }


def test_only_orientation_is_kept_from_exif() -> None:
    exif = Image.Exif()
    exif[ExifTags.Base.Orientation] = 6
    exif[ExifTags.Base.Artist] = "Jeanne"
    document = _extract(make_jpeg(exif=exif))
    assert (document.source_format, document.metadata["orientation"]) == ("jpeg", 6)
    assert "Jeanne" not in document.model_dump_json()


def test_pixels_are_never_decoded(monkeypatch: pytest.MonkeyPatch) -> None:
    def _forbidden(*_: object) -> None:
        raise AssertionError("décodage interdit")

    monkeypatch.setattr("PIL.ImageFile.ImageFile.load", _forbidden)
    assert _extract(make_png()).metadata["width"] == 40


@pytest.mark.parametrize("content", [b"\x89PNG\r\n\x1a\n" + b"\x00" * 40, make_png()[:60]])
def test_corrupted_image_is_refused(content: bytes) -> None:
    with pytest.raises(err.FileInvalidError):
        _extract(content)
