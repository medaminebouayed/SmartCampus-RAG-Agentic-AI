"""Registre des modèles multilingues et API publique de rendu.

Langues acceptées :
* `fr` (français) — alias : `fr-fr`, `french` ;
* `tn` (tunisien / Derja) — alias : `derja`, `tun`, `tunisien` ;
* `arabizi` — alias : `arabizi_tn`, `ar-tn`.

Événements acceptés : `otp`, `confirmation`, `relance`, `rappel_rdv`,
`compte_cree`, `recommandation`, `refus`. Pour rester compatible avec le
contrat §6 qui parle de `rdv`, cet alias est accepté et renvoie `rappel_rdv`.

Tous les modèles sont du texte brut ; les valeurs du contexte sont échappées
par `rendre()` (voir `app.templates.base`).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.core.config import settings
from app.core.errors import langue_inconnue, template_inconnu
from app.templates import arabizi, derja, fr
from app.templates.base import MessageModele, nettoyer_valeur, rendre

# ----------------------------------------------------------------------
# Registre principal : une langue -> un dictionnaire événement -> modèle.
# ----------------------------------------------------------------------
REGISTRES: dict[str, dict[str, MessageModele]] = {
    "fr": fr.TEMPLATES,
    "tn": derja.TEMPLATES,
    "arabizi": arabizi.TEMPLATES,
}

# Aliases d'entrée (API et événements remontés par le core-backend).
LANGUE_ALIASES: dict[str, str] = {
    "fr": "fr",
    "fr-fr": "fr",
    "fr_fr": "fr",
    "french": "fr",
    "tn": "tn",
    "tun": "tn",
    "derja": "tn",
    "tunisien": "tn",
    "arabizi": "arabizi",
    "arabizi_tn": "arabizi",
    "arabizi-tn": "arabizi",
    "ar-tn": "arabizi",
}

TEMPLATE_ALIASES: dict[str, str] = {
    "rdv": "rappel_rdv",
    "rappel-rdv": "rappel_rdv",
    "rappel rdv": "rappel_rdv",
}

NOMS_TEMPLATES: frozenset[str] = frozenset(fr.TEMPLATES)


def _verifier_coherence() -> None:
    """Garde-fou au démarrage : les trois langues doivent être complètes."""
    for langue, registre in REGISTRES.items():
        manquants = NOMS_TEMPLATES - set(registre)
        if manquants:
            raise RuntimeError(
                f"Modèles manquants pour la langue {langue} : {sorted(manquants)}"
            )


_verifier_coherence()


def normaliser_langue(language: str | None) -> str:
    """Mappe une langue demandée vers `fr`, `tn` ou `arabizi`."""
    if language is None or not str(language).strip():
        return settings.DEFAULT_LANGUAGE
    cle = str(language).strip().lower().replace("_", "-")
    # `arabizi_tn` devient `arabizi-tn` après normalisation : on tente aussi
    # la forme d'origine pour couvrir les deux écritures.
    normalizee = LANGUE_ALIASES.get(cle) or LANGUE_ALIASES.get(str(language).strip().lower())
    if normalizee is None:
        raise langue_inconnue(str(language))
    return normalizee


def normaliser_template(template: str) -> str:
    """Mappe un nom de modèle (ou alias) vers son nom canonique."""
    cle = str(template).strip().lower()
    canonique = TEMPLATE_ALIASES.get(cle, cle)
    if canonique not in NOMS_TEMPLATES:
        raise template_inconnu(template)
    return canonique


def obtenir_modele(template: str, language: str | None = None) -> MessageModele:
    """Retourne le modèle (sujet + corps) pour un événement et une langue."""
    langue = normaliser_langue(language)
    canonique = normaliser_template(template)
    return REGISTRES[langue][canonique]


def rendre_message(
    template: str,
    language: str | None,
    contexte: Mapping[str, Any],
) -> MessageModele:
    """Rend un modèle avec un contexte échappé (jamais d'HTML injecté)."""
    return rendre(obtenir_modele(template, language), contexte)


__all__ = [
    "LANGUE_ALIASES",
    "NOMS_TEMPLATES",
    "REGISTRES",
    "TEMPLATE_ALIASES",
    "MessageModele",
    "nettoyer_valeur",
    "normaliser_langue",
    "normaliser_template",
    "obtenir_modele",
    "rendre",
    "rendre_message",
]
