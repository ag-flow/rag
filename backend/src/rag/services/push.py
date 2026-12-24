from __future__ import annotations

import re

import structlog

from rag.api.errors import InvalidPath, UnresolvedTemplateVariable

log = structlog.get_logger(__name__)

_PATH_MAX_LEN = 1024
_BAD_SEGMENT = re.compile(r"(^|/)\.\.(/|$)")
# Placeholder de gabarit resté littéral : `{event.blockSlug}`, `{title}`. Seuls
# des identifiants (pointés ou non) entre accolades : une accolade isolée ou un
# objet JSON ne correspond pas.
_UNRESOLVED_PLACEHOLDER = re.compile(r"\{[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*\}")
# Racine des variables de l'automate docflow : jamais un paramètre de route.
_EVENT_PLACEHOLDER_PREFIX = "{event."


def normalize_path(raw: str) -> str:
    """Normalise et valide un path POSIX relatif.

    - remplace ``\\`` par ``/``
    - rejette : NUL byte, leading ``/``, segments ``..``, vide, > 1024 chars
    """
    if "\x00" in raw:
        raise InvalidPath("path_contains_nul")
    p = raw.replace("\\", "/")
    if p.startswith("/"):
        raise InvalidPath("path_must_be_relative")
    if _BAD_SEGMENT.search(p):
        raise InvalidPath("path_traversal_forbidden")
    if not p or len(p) > _PATH_MAX_LEN:
        raise InvalidPath("path_invalid_length")
    return p


def _title_placeholders(title: str) -> list[str]:
    """Variables non substituées d'un titre, vide si les accolades sont du texte.

    Un titre cite légitimement une route (`/health/{role}`) : `{role}` seul ne
    prouve rien. On n'accuse l'émetteur que devant une variable `{event.…}` ou un
    titre réduit à une variable — quitte à laisser passer un `{title}` noyé dans
    du texte, moins grave que refuser un document valide.
    """
    variables = _UNRESOLVED_PLACEHOLDER.findall(title)
    from_event = any(v.startswith(_EVENT_PLACEHOLDER_PREFIX) for v in variables)
    if from_event or _UNRESOLVED_PLACEHOLDER.fullmatch(title.strip()):
        return variables
    return []


def reject_unresolved_placeholders(*, workspace: str, path: str, title: str | None) -> None:
    """Refuse un push dont le path ou le titre porte une variable de gabarit
    non substituée par l'émetteur.

    L'automate docflow a longtemps envoyé `{event.blockSlug}` tel quel : chemins
    inutilisables et en-tête de chunk embeddé avec la chaîne parasite, sans que
    rien ne le signale (ticket 14a62570). Refuser plutôt qu'indexer en silence :
    l'émetteur reçoit un 422 qui nomme les variables. Le CONTENU n'est pas
    contrôlé, volontairement : une doc peut légitimement citer `{title}`. Le
    DELETE n'appelle pas cette garde, pour pouvoir purger les paths pollués.
    """
    found = {
        "path": _UNRESOLVED_PLACEHOLDER.findall(path),
        "title": _title_placeholders(title or ""),
    }
    for field, variables in found.items():
        if variables:
            log.warning(
                "push.rejected_unresolved_template_variable",
                workspace=workspace,
                field=field,
                variables=variables,
            )
            raise UnresolvedTemplateVariable(field, variables)
