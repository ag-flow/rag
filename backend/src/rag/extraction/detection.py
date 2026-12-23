"""Vérification du type réel d'un fichier, sans se fier au nom ni au client."""

from __future__ import annotations

import io
import struct
import zipfile
from collections.abc import Callable

from rag.extraction.errors import (
    ArchiveLimitError,
    FileEmptyError,
    FileInvalidError,
    FileProtectedError,
    FileTypeMismatchError,
    UnsupportedFormatError,
)

MAX_ARCHIVE_ENTRIES = 5_000
MAX_ARCHIVE_UNCOMPRESSED_BYTES = 300 * 1024 * 1024
_MAX_CENTRAL_DIRECTORY_BYTES = 2 * 1024 * 1024

_OLE_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
# Word et PowerPoint chiffrent en rangeant le paquet dans un conteneur OLE.
_OLE_ENCRYPTED_STREAM = "EncryptedPackage".encode("utf-16-le")
_PDF_HEADER_WINDOW = 1024
_EOCD = b"PK\x05\x06"
_EOCD_SIZE = 22
_ZIP64_LOCATOR = b"PK\x06\x07"
_ZIP64_LOCATOR_SIZE = 20
_ZIP_COMMENT_MAX = 65_535


def verify_content(extension: str, content: bytes) -> None:
    """Lève une erreur typée si le contenu n'est pas ce qu'annonce l'extension."""
    checker = _CHECKERS.get(extension)
    if checker is None:
        # Fermé par défaut : un format qu'on ne sait pas reconnaître n'atteint
        # jamais un parseur, même si un plugin déclare son extension.
        raise UnsupportedFormatError(f"format non pris en charge : {extension}")
    if not content:
        raise FileEmptyError("le fichier est vide")
    checker(extension, content)


def _mismatch(extension: str) -> FileTypeMismatchError:
    return FileTypeMismatchError(f"le contenu du fichier n'est pas du type {extension}")


def _check_signature(signature: bytes) -> Callable[[str, bytes], None]:
    def check(extension: str, content: bytes) -> None:
        if not content.startswith(signature):
            raise _mismatch(extension)

    return check


def _check_pdf(extension: str, content: bytes) -> None:
    # La norme tolère des octets avant l'en-tête, et des lecteurs les acceptent.
    if b"%PDF-" not in content[:_PDF_HEADER_WINDOW]:
        raise _mismatch(extension)


def _check_office(main_part: str) -> Callable[[str, bytes], None]:
    def check(extension: str, content: bytes) -> None:
        if content.startswith(_OLE_SIGNATURE):
            if _OLE_ENCRYPTED_STREAM in content:
                raise FileProtectedError("le fichier est protégé par mot de passe")
            raise _mismatch(extension)
        if not content.startswith(b"PK"):
            raise _mismatch(extension)
        entries = _archive_entries(content)
        if main_part not in {entry.filename for entry in entries}:
            raise _mismatch(extension)

    return check


def _archive_entries(content: bytes) -> list[zipfile.ZipInfo]:
    _check_central_directory(content)
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            entries = archive.infolist()
    except (zipfile.BadZipFile, ValueError, struct.error, NotImplementedError) as exc:
        raise FileInvalidError("le fichier est corrompu") from exc
    # Les tailles déclarées suffisent : zipfile ne lit jamais au-delà d'elles.
    total = sum(entry.file_size for entry in entries)
    if len(entries) > MAX_ARCHIVE_ENTRIES or total > MAX_ARCHIVE_UNCOMPRESSED_BYTES:
        raise ArchiveLimitError("le fichier décompressé dépasse les limites autorisées")
    return entries


def _check_central_directory(content: bytes) -> None:
    """Borne le répertoire AVANT zipfile, qui en charge chaque entrée en mémoire."""
    start = max(0, len(content) - _EOCD_SIZE - _ZIP_COMMENT_MAX)
    position = content.rfind(_EOCD, start)
    if position < 0 or position + _EOCD_SIZE > len(content):
        raise FileInvalidError("le fichier est corrompu")
    locator = max(0, position - _ZIP64_LOCATOR_SIZE)
    size = int.from_bytes(content[position + 12 : position + 16], "little")
    # ZIP64 déplace la taille ailleurs et permettrait de contourner la borne ;
    # aucun document sous notre limite de taille n'en a besoin.
    zip64 = content[locator:position].startswith(_ZIP64_LOCATOR)
    if zip64 or size > _MAX_CENTRAL_DIRECTORY_BYTES:
        raise ArchiveLimitError("le fichier décompressé dépasse les limites autorisées")


_JPEG = _check_signature(b"\xff\xd8\xff")
_CHECKERS: dict[str, Callable[[str, bytes], None]] = {
    ".docx": _check_office("word/document.xml"),
    ".pptx": _check_office("ppt/presentation.xml"),
    ".pdf": _check_pdf,
    ".png": _check_signature(b"\x89PNG\r\n\x1a\n"),
    ".jpg": _JPEG,
    ".jpeg": _JPEG,
}
