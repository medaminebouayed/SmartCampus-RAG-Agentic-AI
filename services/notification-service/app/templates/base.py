"""Types de base et moteur de rendu sécurisé des modèles de messages.

Le rendu est volontairement très simple : les modèles sont du **texte brut**
contenant des marqueurs `{{variable}}`. Aucun moteur de template capable
d'exécuter du code (Jinja, Mako, ...) n'est utilisé, ce qui élimine toute
injection de template côté serveur.

Sécurité appliquée à chaque valeur du contexte :
* échappement HTML via `html.escape` (`<`, `>`, `&`, `"`, `'`), même si le
  message est envoyé en `text/plain` : défense en profondeur si un client
  affichait le message en HTML ;
* suppression des caractères de contrôle (y compris CRLF) pour empêcher
  l'injection d'en-têtes SMTP dans le sujet ;
* troncature à `MAX_CONTEXT_VALUE_LENGTH` pour éviter les abus.

Le sujet est en outre normalisé sur une seule ligne.
"""

from __future__ import annotations

import html
import re
import unicodedata
from collections.abc import Mapping
from typing import Any, NamedTuple

from app.core.config import settings


class MessageModele(NamedTuple):
    """Un modèle de notification : sujet et corps, tous deux avec `{{...}}`."""

    sujet: str
    corps: str


# Reconnaît `{{variable}}` et `{{ variable }}` (espaces tolérés).
_MARQUEUR = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")


def nettoyer_valeur(valeur: Any, longueur_max: int | None = None) -> str:
    """Convertit une valeur de contexte en texte sûr, échappé et borné."""
    if valeur is None:
        texte = ""
    elif isinstance(valeur, (dict, list, tuple, set)):
        # Représentation déterministe et lisible pour les objets complexes.
        texte = str(valeur)
    else:
        texte = str(valeur)

    # Les caractères de contrôle (CR/LF, NUL, etc.) sont retirés : ils sont
    # vecteurs d'injection d'en-têtes ou de corruption du message.
    texte = "".join(
        caractere
        for caractere in texte
        if unicodedata.category(caractere)[0] != "C"  # retire CR, LF, TAB, NUL...
    )

    borne = longueur_max if longueur_max is not None else settings.MAX_CONTEXT_VALUE_LENGTH
    if len(texte) > borne:
        texte = texte[:borne] + "…"

    # quote=True protège aussi les guillemets utilisés dans un attribut HTML.
    return html.escape(texte, quote=True)


def nettoyer_sujet(sujet: str) -> str:
    """Force un sujet d'e-mail monoligne (anti CRLF / header folding abusif)."""
    return " ".join(sujet.replace("\r", " ").replace("\n", " ").split())


def rendre(
    modele: MessageModele,
    contexte: Mapping[str, Any],
    *,
    longueur_max: int | None = None,
) -> MessageModele:
    """Remplace tous les marqueurs par des valeurs échappées.

    Une variable absente du contexte devient une chaîne vide : l'e-mail est
    toujours envoyable, même si le core-backend fournit un contexte partiel.
    """

    def substitution(match: re.Match[str]) -> str:
        return nettoyer_valeur(contexte.get(match.group(1)), longueur_max)

    sujet = nettoyer_sujet(_MARQUEUR.sub(substitution, modele.sujet))
    corps = _MARQUEUR.sub(substitution, modele.corps)
    return MessageModele(sujet=sujet, corps=corps)
