"""Moteur Casbin : matrice RBAC V / C / E / R.

Le modèleRBAC est chargé depuis ``rbac_model.conf`` et la politique depuis
``rbac_policy.csv``. Le contrôle d'affectation enseignant (Table 33) est plus
fin que RBAC et est implémenté séparément par :func:`verifier_affectation`,
qui renvoie ``CANDIDATE_003`` (403).
"""

import os
from functools import lru_cache
from typing import Optional

import casbin

from app.core.exceptions import CandidateNotAssignedException


@lru_cache(maxsize=1)
def get_casbin_enforcer() -> casbin.Enforcer:
    """Charge et met en cache l'enforcer Casbin (fichiers relatifs au module)."""
    dossier = os.path.dirname(os.path.abspath(__file__))
    return casbin.Enforcer(
        os.path.join(dossier, "rbac_model.conf"),
        os.path.join(dossier, "rbac_policy.csv"),
    )


def check_permission(role: str, chemin: str, methode: str) -> bool:
    """Vérifie ``(role, chemin, méthode)`` contre la politique Casbin."""
    try:
        return bool(get_casbin_enforcer().enforce(role, chemin, methode))
    except Exception:
        # En cas d'incident Casbin, la dépendance require_roles reste la
        # barrière authoritative ; on refuse néanmoins par défaut.
        return False


def verifier_affectation(
    enseignant_utilisateur_id: int,
    candidat_enseignant_affecte_id: Optional[int],
) -> None:
    """Applique la Table 33 : enseignant uniquement sur ses candidats affectés."""
    if candidat_enseignant_affecte_id is None or candidat_enseignant_affecte_id != enseignant_utilisateur_id:
        raise CandidateNotAssignedException(
            "CANDIDATE_003 : ce candidat n'est pas affecté à cet enseignant"
        )


# Alias conservé pour les modules historiciques (même sémantique, même erreur).
verify_teacher_assignment = verifier_affectation
