"""Tests unitaires de la coercion typée lors de l'ingestion structurée.

Le LLM peut retourner des durées comme ``"3 ans"`` ou ``"1 mois"`` pour une
colonne entière exprimée en années. Seules les valeurs non ambiguës doivent être
écrites ; les autres sont ignorées sans rendre la session SQL inutilisable.
"""

from app.db.models import Formation
from app.services.ingestion import _valeur_typée


def test_duree_annees_est_convertie() -> None:
    """Une durée littérale en années est convertible en entier."""
    formation = Formation(nom="Licence test", universite="IIT")
    assert _valeur_typée(formation, "duree", "3 ans") == 3
    assert _valeur_typée(formation, "duree", 3) == 3


def test_duree_en_mois_est_ignoree() -> None:
    """'1 mois' n'est pas une durée en années : aucune valeur n'est inventée."""
    formation = Formation(nom="Licence test", universite="IIT")
    assert _valeur_typée(formation, "duree", "1 mois") is None
