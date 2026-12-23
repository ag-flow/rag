"""Extracteur d'images : reconnaît le fichier, sans prétendre en lire le contenu."""

from __future__ import annotations

import io

from PIL import ExifTags, Image

from rag.extraction.contract import ExtractorConfig, ExtractorManifest, SourceFile
from rag.extraction.document import ExtractedDocument, MetadataValue
from rag.extraction.errors import FileInvalidError

_FORMATS = ("PNG", "JPEG")


class ImageConfig(ExtractorConfig):
    """Aucun réglage tant que l'OCR et la vision sont hors périmètre."""


class ImageExtractor:
    manifest = ExtractorManifest(
        slug="image",
        label="Image (métadonnées, sans OCR)",
        version="1.0.0",
        extensions=frozenset({".png", ".jpg", ".jpeg"}),
        mime_types=frozenset({"image/png", "image/jpeg", "image/jpg"}),
        capabilities=frozenset({"metadata"}),
        config_model=ImageConfig,
    )

    def extract(self, source: SourceFile, config: ExtractorConfig) -> ExtractedDocument:
        metadata = _read_metadata(source.content)
        return ExtractedDocument(
            source_format=str(metadata["format"]),
            extractor_slug=self.manifest.slug,
            extractor_version=self.manifest.version,
            textual=False,
            metadata=metadata,
        )

    def healthcheck(self) -> None:
        Image.init()


def _read_metadata(content: bytes) -> dict[str, MetadataValue]:
    try:
        with Image.open(io.BytesIO(content), formats=_FORMATS) as image:
            # Le contrôle d'intégrité rend l'objet inutilisable ensuite.
            image.verify()
        with Image.open(io.BytesIO(content), formats=_FORMATS) as image:
            # Seule l'orientation est lue de l'EXIF : le reste (position, auteur,
            # appareil) est personnel et n'a pas à quitter le fichier.
            orientation = _read_exif(image).get(ExifTags.Base.Orientation)
            metadata: dict[str, MetadataValue] = {
                "format": str(image.format).lower(),
                "width": image.width,
                "height": image.height,
                "color_mode": image.mode,
                "orientation": orientation if isinstance(orientation, int) else None,
            }
    except MemoryError:
        raise
    except Exception as exc:
        # Pillow lève selon le défaut OSError, SyntaxError ou DecompressionBombError.
        raise FileInvalidError("l'image est corrompue ou illisible") from exc
    return metadata


def _read_exif(image: Image.Image) -> Image.Exif:
    # Pas `image.getexif()` : sur un PNG sans EXIF, il décode l'image entière.
    exif = Image.Exif()
    exif.load(image.info.get("exif", b""))
    return exif


EXTRACTOR = ImageExtractor()
