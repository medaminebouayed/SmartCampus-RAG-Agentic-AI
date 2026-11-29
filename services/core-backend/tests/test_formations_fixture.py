"""Le catalogue n'est pas semé : les tests créent leurs propres formations.

La règle du projet interdit toute valeur officielle inventée (tarif, durée,
prérequis, matière). ``seed_database`` ne crée donc plus de formation. Ce test
vérifie que le catalogue peut être rempli par une fixture locale, exactement
comme le fera ``make ingest`` via ``/internal/structured/upsert``.
"""

import pytest

from app.db.models import Formation, Universite
from app.services.ingestion import lister_formations


@pytest.mark.asyncio
async def test_catalogue_est_rempli_par_une_fixture_de_test(db_session):
    """Une formation créée par le test est bien exposée par le catalogue."""
    formation = Formation(
        nom="Formation fictive de test (non officielle)",
        universite=Universite.ISB,
        description="Fixture de test - aucune valeur officielle inventee",
    )
    db_session.add(formation)
    await db_session.commit()

    try:
        catalogue = await lister_formations(db_session)
        assert catalogue["total"] >= 1
        assert any(
            item["nom"] == formation.nom and item["universite"] == "ISB"
            for item in catalogue["items"]
        )
    finally:
        await db_session.delete(formation)
        await db_session.commit()
