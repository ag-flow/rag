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
