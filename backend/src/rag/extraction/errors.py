from __future__ import annotations

from typing import ClassVar


class ExtractionError(Exception):
    """Erreur du domaine d'extraction.

    `code` est la partie stable, destinée aux clients et aux jobs ; le message
    est lisible et ne contient jamais de détail interne d'un parseur.
    """

    code: ClassVar[str] = "extraction_error"


class ExtractorNotInstalledError(ExtractionError):
    code = "extractor_not_installed"


class ExtractorUnavailableError(ExtractionError):
    """Plugin installé mais inutilisable : non conforme ou dépendance absente."""

    code = "extractor_unavailable"


class ExtractorDisabledError(ExtractionError):
    code = "extractor_disabled"


class InvalidExtractorParamsError(ExtractionError):
    code = "invalid_extractor_params"


class InvalidExtensionError(ExtractionError):
    code = "invalid_extension"


class IncompatibleExtractorError(ExtractionError):
    """L'extracteur visé ne sait pas lire cette extension."""

    code = "extractor_incompatible"


class NoExtractionStrategyError(ExtractionError):
    code = "no_extraction_strategy"


class ExtractionStrategyNotFoundError(ExtractionError):
    code = "extraction_strategy_not_found"


class ExtractionStrategyDisabledError(ExtractionError):
    code = "extraction_strategy_disabled"


class ExtractionStrategySlugConflictError(ExtractionError):
    code = "extraction_strategy_slug_conflict"


class InvalidExtractionStrategyError(ExtractionError):
    code = "invalid_extraction_strategy"


class ExtractionStrategyInUseError(ExtractionError):
    code = "extraction_strategy_in_use"


class ExtractionBindingNotFoundError(ExtractionError):
    code = "extraction_binding_not_found"


class UnsupportedFormatError(ExtractionError):
    """Extension dont le service ne sait pas vérifier le contenu réel."""

    code = "format_unsupported"


class FileEmptyError(ExtractionError):
    code = "file_empty"


class FileTooLargeError(ExtractionError):
    code = "file_too_large"


class FileTypeMismatchError(ExtractionError):
    """Contenu réel ou type déclaré incohérent avec l'extension."""

    code = "file_type_mismatch"


class FileProtectedError(ExtractionError):
    code = "file_protected"


class FileInvalidError(ExtractionError):
    """Fichier corrompu ou illisible par le parseur."""

    code = "file_invalid"


class ArchiveLimitError(ExtractionError):
    """Archive Office dont la décompression dépasserait les limites."""

    code = "archive_limit_exceeded"


class NoExtractableTextError(ExtractionError):
    code = "no_extractable_text"


class OcrRequiredError(ExtractionError):
    code = "ocr_required"


class ExtractedTextTooLargeError(ExtractionError):
    code = "extracted_text_too_large"


class ExtractionTimeoutError(ExtractionError):
    code = "extraction_timeout"


class ExtractionResourceLimitError(ExtractionError):
    code = "extraction_resource_limit"


class ExtractionFailedError(ExtractionError):
    """Échec inattendu d'un extracteur ; le détail reste dans les journaux."""

    code = "extraction_failed"


def error_from_code(code: str, message: str) -> ExtractionError:
    """Reconstruit l'erreur typée transmise par le processus d'extraction."""
    for cls in ExtractionError.__subclasses__():
        if cls.code == code:
            return cls(message)
    return ExtractionFailedError(message)
