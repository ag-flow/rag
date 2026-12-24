from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

import structlog
from fastapi import Request

log = structlog.get_logger(__name__)

# Codes stables levés par nos validateurs (`source_url_must_be_http`…).
_REASON_CODE = re.compile(r"[a-z][a-z0-9_]*")
_VALUE_ERROR_PREFIX = "Value error, "
_MAX_LOGGED_ERRORS = 10


def _rejection_reason(error: Mapping[str, Any]) -> str:
    """Code du validateur, sinon type Pydantic de l'erreur (`missing`…).

    Un message libre n'est jamais repris : certains validateurs y citent la valeur
    reçue (`algo inconnu : '…'`), qui peut être un secret posé dans le mauvais champ.
    """
    code = str(error.get("msg") or "").removeprefix(_VALUE_ERROR_PREFIX)
    if error.get("type") == "value_error" and _REASON_CODE.fullmatch(code):
        return code
    return str(error.get("type") or "unknown")


def _rejected_field(error: Mapping[str, Any]) -> str:
    loc = tuple(error.get("loc") or ())
    # Le nom d'un champ non déclaré est écrit par l'appelant, pas par notre schéma :
    # on ne garde que son emplacement.
    if error.get("type") == "extra_forbidden":
        loc = loc[:-1]
    return ".".join(str(part) for part in loc)


def validation_reasons(errors: Sequence[Mapping[str, Any]]) -> list[str]:
    """Motifs `champ: raison` d'un refus de validation, sans aucune valeur reçue."""
    return [f"{_rejected_field(e)}: {_rejection_reason(e)}" for e in errors[:_MAX_LOGGED_ERRORS]]


def log_rejection(request: Request, status_code: int, reasons: list[str]) -> None:
    """Le journal d'accès ne donne que le code HTTP : sans cette ligne, un push refusé
    en masse ne se diagnostique que chez l'émetteur."""
    log.warning(
        "request.rejected",
        method=request.method,
        path=request.url.path,
        status_code=status_code,
        reasons=reasons,
    )
