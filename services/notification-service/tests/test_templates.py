"""Tests des modèles multilingues et du rendu sécurisé.

Vérifie notamment qu'aucune balise HTML / aucun CRLF ne peut être injecté
via le contexte, et que les sept événements existent dans les trois langues.
"""

from __future__ import annotations

import re

import pytest

from app.core.errors import SmartCampusError
from app.templates import (
    NOMS_TEMPLATES,
    REGISTRES,
    normaliser_langue,
    normaliser_template,
    rendre_message,
)
from app.templates.base import nettoyer_valeur

MARQUEUR = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")


def variables(modele) -> set[str]:
    """Extrait les noms de variables d'un modèle (sujet + corps)."""
    return set(MARQUEUR.findall(modele.sujet + "\n" + modele.corps))


@pytest.mark.parametrize("langue", sorted(REGISTRES))
@pytest.mark.parametrize("template", sorted(NOMS_TEMPLATES))
def test_modele_complet_et_sans_marqueur_residuel(langue: str, template: str) -> None:
    """Chaque couple langue/événement rend un sujet et un corps non vides."""
    contexte = {nom: "valeur" for nom in variables(REGISTRES[langue][template])}
    rendu = rendre_message(template, langue, contexte)
    assert rendu.sujet.strip()
    assert rendu.corps.strip()
    assert "{{" not in rendu.sujet
    assert "{{" not in rendu.corps
    assert "valeur" in rendu.corps


def test_memes_variables_dans_les_trois_langues() -> None:
    """Un même contexte doit convenir au français, derja et arabizi."""
    for template in sorted(NOMS_TEMPLATES):
        ensembles = {
            frozenset(variables(registre[template])) for registre in REGISTRES.values()
        }
        assert len(ensembles) == 1, f"Variables incohérentes pour {template}"


def test_les_sept_evenements_sont_presentes() -> None:
    """Conformité au cahier des charges (OTP, confirmation, relance, ...)."""
    assert NOMS_TEMPLATES == {
        "otp", "confirmation", "relance", "rappel_rdv",
        "compte_cree", "recommandation", "refus",
    }


def test_echappement_html_du_contexte() -> None:
    """Une valeur '<script>' ne doit jamais sortir telle quelle du rendu."""
    attaque = "<script>alert('x')</script>&\""
    rendu = rendre_message("otp", "fr", {"prenom": attaque, "code": "123456"})
    assert "<script>" not in rendu.corps
    assert "<script>" not in rendu.sujet
    assert "&lt;script&gt;" in rendu.corps
    assert "&#x27;" in rendu.corps      # guillemet simple échappé
    assert "&amp;" in rendu.corps
    assert "123456" in rendu.corps


def test_sujet_est_monoligne_anti_injection_den_tetes() -> None:
    """Les CRLF du contexte sont supprimés du sujet (header injection)."""
    rendu = rendre_message(
        "confirmation", "fr", {"prenom": "Amina\r\nBcc: attaquant@example.tn"}
    )
    assert "\n" not in rendu.sujet
    assert "\r" not in rendu.sujet
    # Les caractères de contrôle sont retirés : plus aucune ligne d'en-tête
    # ne peut être forgée dans le sujet.
    # Le corps contient la valeur nettoyée, mais plus aucun saut de ligne
    # forgé par l'attaquant.
    assert "AminaBcc:" in rendu.corps
    assert "\r" not in rendu.corps


def test_valeur_trop_longue_est_tronquee() -> None:
    """Les valeurs sont bornées pour éviter les abus de taille."""
    résultat = nettoyer_valeur("a" * 5000, longueur_max=20)
    assert résultat.endswith("…")
    assert len(résultat) <= 21


@pytest.mark.parametrize(
    "entree,attendu",
    [
        ("fr", "fr"), ("fr-FR", "fr"), ("french", "fr"),
        ("tn", "tn"), ("derja", "tn"), ("tun", "tn"),
        ("arabizi", "arabizi"), ("arabizi_tn", "arabizi"),
        (None, "fr"),
    ],
)
def test_alias_de_langues(entree: str | None, attendu: str) -> None:
    """Toutes les variantes usuelles sont acceptées."""
    assert normaliser_langue(entree) == attendu


def test_langue_et_template_inconnus_sont_des_erreurs_standard() -> None:
    """Les entrées invalides portent le code NOTIF_001."""
    with pytest.raises(SmartCampusError) as langue:
        normaliser_langue("klingon")
    assert langue.value.code == "NOTIF_001"

    with pytest.raises(SmartCampusError) as template:
        normaliser_template("inexistant")
    assert template.value.code == "NOTIF_001"


def test_alias_rdv_pointe_vers_rappel_rdv() -> None:
    """Le contrat §6 parle de `rdv`, le modèle canonique est `rappel_rdv`."""
    assert normaliser_template("rdv") == "rappel_rdv"
    assert rendre_message("rdv", "fr", {}).sujet == rendre_message(
        "rappel_rdv", "fr", {}
    ).sujet
