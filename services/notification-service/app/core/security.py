"""Sécurité interne : identifiant de requête et jeton inter-services.

Deux responsabilités :
1. Fabriquer / assainir le `request_id` (`req_<uuid>`) utilisé dans l'enveloppe
   d'erreur standard et dans tous les logs d'envoi.
2. Vérifier l'en-tête `X-Internal-Token` sur toutes les routes `/internal/*`
   avec `hmac.compare_digest` (comparaison à temps constant).

Rappel du modèle de rôles (CONTRACTS.md §0) : Candidat (C), Enseignant (E),
Responsable (R) et Visiteur (V). Il n'existe **aucun** rôle Admin ; le
Responsable est l'administrateur unifié IIT + ISB. Les destinataires d'escalade
sont donc des Responsables.
"""

from __future__ import annotations

import hmac
import re
import uuid
from collections.abc import Mapping
from typing import Any

from fastapi import Request, status

from app.core.config import settings
from app.core.errors import SmartCampusError

# Préfixe canonique demandé par le contrat §7.
REQUEST_ID_PREFIX = "req_"
# Un request_id ne doit jamais contenir de CRLF (injection dans les en-têtes).
_REQUEST_ID_SAFE = re.compile(r"[^A-Za-z0-9_.-]")


def new_request_id() -> str:
    """Génère un identifiant de corrélation unique (`req_<uuid4>`)."""
    return f"{REQUEST_ID_PREFIX}{uuid.uuid4()}"


def normalize_request_id(valeur: str | None) -> str:
    """Reprend un `X-Request-Id` fourni, ou en génère un nouveau.

    La valeur reçue est tronquée et filtrée : elle peut provenir d'un client
    non fiable et se retrouver dans des en-têtes HTTP et des logs.
    """
    if not valeur:
        return new_request_id()
    assaini = _REQUEST_ID_SAFE.sub("", valeur.strip())[:128]
    if not assaini:
        return new_request_id()
    if assaini.startswith(REQUEST_ID_PREFIX):
        return assaini
    return f"{REQUEST_ID_PREFIX}{assaini}"


def request_id_from(headers: Mapping[str, Any]) -> str:
    """Extrait l'identifiant de corrélation des en-têtes d'une requête."""
    brut = headers.get("x-request-id") or headers.get("X-Request-Id")
    return normalize_request_id(str(brut) if brut is not None else None)


def token_valide(attendu: str, fourni: str | None) -> bool:
    """Compare le jeton interne en temps constant ; refuse les valeurs vides."""
    if not attendu or not fourni:
        return False
    return hmac.compare_digest(attendu, fourni)


async def require_internal_token(request: Request) -> None:
    """Dépendance de défense en profondeur pour les routeurs `/internal/*`.

    Le contrôle principal est effectué dans le middleware (afin de couvrir
    même une route inconnue). Cette dépendance garantit qu'aucun endpoint
    interne ne puisse être ajouté par la suite sans protection.
    """
    fourni = request.headers.get("X-Internal-Token")
    attendu = settings.internal_token_value
    if not fourni:
        raise SmartCampusError(
            "AUTH_001",
            "En-tête X-Internal-Token requis",
            status.HTTP_401_UNAUTHORIZED,
        )
    if not token_valide(attendu, fourni):
        raise SmartCampusError(
            "AUTH_004",
            "Jeton interne invalide",
            status.HTTP_403_FORBIDDEN,
        )
