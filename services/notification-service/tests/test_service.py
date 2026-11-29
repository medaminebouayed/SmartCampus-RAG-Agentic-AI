"""Tests unitaires du service métier, du retry et de la job de relances.

Tout est simulé : le transport SMTP est un objet en mémoire et le store
d'idempotence un dictionnaire. Aucun appel réseau n'est effectué.
"""

from __future__ import annotations

import asyncio
import logging

import httpx
import pytest

from app.core.errors import SmartCampusError
from app.service import AiosmtplibTransport, NotificationService, ReminderRunner

REQUETE = "req_test_service"


@pytest.mark.asyncio
async def test_envoi_et_journalisation_avec_request_id(
    service: NotificationService, smtp, caplog
) -> None:
    """Un envoi réussi journalise bien le request_id et le modèle rendu."""
    caplog.set_level(logging.INFO, logger="smartcampus.notification")
    resultat = await service.send_email(
        to="amina@example.tn",
        template="otp",
        context={"code": "123456", "prenom": "Amina"},
        language="fr",
        request_id=REQUETE,
    )
    assert resultat.status == "sent"
    assert len(smtp.messages) == 1
    assert "123456" in smtp.messages[0]["body"]
    assert smtp.messages[0]["request_id"] == REQUETE
    assert REQUETE in caplog.text
    assert "email_sent" in caplog.text


@pytest.mark.asyncio
async def test_idempotence_avec_cle_explicite(service: NotificationService, smtp) -> None:
    """Une même clé ne produit qu'un seul e-mail."""
    arguments = {
        "to": "amina@example.tn",
        "template": "confirmation",
        "context": {"prenom": "Amina", "formation": "Génie Logiciel"},
        "language": "tn",
        "request_id": REQUETE,
        "idempotency_key": "evenement-42",
    }
    premier = await service.send_email(**arguments)
    second = await service.send_email(**arguments)

    assert premier.status == "sent"
    assert second.status == "skipped_duplicate"
    assert second.previous_status == "sent"
    assert len(smtp.messages) == 1


@pytest.mark.asyncio
async def test_payload_identique_donne_la_meme_cle(service: NotificationService, smtp) -> None:
    """Sans clé fournie, un hash du contexte assure la dé-duplication."""
    arguments = {
        "to": "amina@example.tn",
        "template": "relance",
        "context": {"prenom": "Amina", "formation": "IIT"},
        "language": "fr",
        "request_id": REQUETE,
    }
    premier = await service.send_email(**arguments)
    second = await service.send_email(**arguments)
    assert premier.idempotency_key == second.idempotency_key
    assert len(smtp.messages) == 1

    # Un contexte différent est un nouvel événement.
    await service.send_email(**{**arguments, "context": {"prenom": "Amina", "formation": "ISB"}})
    assert len(smtp.messages) == 2


@pytest.mark.asyncio
async def test_retry_avec_backoff_puis_succes(config, monkeypatch) -> None:
    """Le transport SMTP réessaie deux fois puis envoie, sans vrai réseau."""
    attentes: list[float] = []

    async def faux_sommeil(second: float) -> None:
        attentes.append(second)
        await asyncio.sleep(0)

    monkeypatch.setattr("app.service._attendre", faux_sommeil)

    class FauxClientSMTP:
        """Client `aiosmtplib` simulé : deux pannes puis succès."""

        is_connected = True

        def __init__(self) -> None:
            self.tentatives = 0

        async def send_message(self, message) -> None:
            self.tentatives += 1
            if self.tentatives <= 2:
                raise ConnectionError("panne SMTP simulée")

    client = FauxClientSMTP()
    transport = AiosmtplibTransport(config)

    async def faux_connect() -> FauxClientSMTP:
        return client

    async def faux_close() -> None:
        return None

    monkeypatch.setattr(transport, "_connecter_si_necessaire", faux_connect)
    monkeypatch.setattr(transport, "_fermer_client", faux_close)

    message_id = await transport.send(
        to="amina@example.tn", subject="Code", body="123456", request_id=REQUETE
    )
    assert message_id.startswith("<")
    assert client.tentatives == 3
    assert attentes == pytest.approx([0.001, 0.002])


@pytest.mark.asyncio
async def test_echecs_epuises_libere_la_cle(
    service: NotificationService, smtp, store, monkeypatch
) -> None:
    """Après épuisement des retries, on renvoie NOTIF_002 et on libère la clé."""

    async def faux_sommeil(second: float) -> None:
        await asyncio.sleep(0)

    monkeypatch.setattr("app.service._attendre", faux_sommeil)
    smtp.fail_times = 99

    with pytest.raises(SmartCampusError) as erreur:
        await service.send_email(
            to="amina@example.tn", template="otp", context={"code": "999999"},
            language="fr", request_id=REQUETE,
        )
    assert erreur.value.code == "NOTIF_002"
    assert erreur.value.status_code == 503
    assert store.keys == {}  # la clé est libérée : un nouvel essai est possible


@pytest.mark.asyncio
async def test_redis_indisponible_bloque_lenvoi(
    service: NotificationService, smtp, store
) -> None:
    """Fail-closed : sans Redis, aucun e-mail ne part (pas de doublon possible)."""
    store.fail_claim = True
    with pytest.raises(SmartCampusError) as erreur:
        await service.send_email(
            to="amina@example.tn", template="otp", context={"code": "123456"},
            language="fr", request_id=REQUETE,
        )
    assert erreur.value.code == "NOTIF_003"
    assert smtp.messages == []


@pytest.mark.asyncio
async def test_destinataire_invalide_refuse(service: NotificationService, smtp) -> None:
    """Une adresse invalide est rejetée avec l'enveloppe de validation."""
    with pytest.raises(SmartCampusError) as erreur:
        await service.send_email(
            to="pas-un-email", template="otp", context={},
            language="fr", request_id=REQUETE,
        )
    assert erreur.value.code == "VALIDATION_FAILED"
    assert smtp.messages == []


@pytest.mark.asyncio
async def test_relances_avec_dedup_et_escalade(
    runner: ReminderRunner, smtp, monkeypatch
) -> None:
    """Les doublons journaliers sont ignorés et l'escalade cible un Responsable."""
    candidats = [
        {
            "id": "CANDIDATE_001",
            "email": "amina@example.tn",
            "prenom": "Amina",
            "formation": "Licence Informatique",
            "language": "derja",
            "attempts": 0,
        },
        {  # même identifiant : dé-duplication par clé journalière
            "id": "CANDIDATE_001",
            "email": "amina@example.tn",
            "prenom": "Amina",
            "language": "fr",
        },
        {  # 3 tentatives >= REMINDER_MAX_ATTEMPTS : escalade vers le R
            "id": "CANDIDATE_002",
            "email": "karim@example.tn",
            "prenom": "Karim",
            "template": "relance",
            "attempts": 3,
            "language": "arabizi",
        },
    ]

    async def faux_fetch(request_id: str) -> list[dict]:
        assert request_id == REQUETE
        return candidats

    monkeypatch.setattr(runner, "fetch_candidates", faux_fetch)
    resultat = await runner.run(REQUETE)

    assert resultat["sent"] == 1
    assert resultat["duplicates"] == 1
    assert resultat["escalated"] == 1
    assert resultat["candidates"] == 3
    assert resultat["errors"] == 0
    assert len(smtp.messages) == 2  # 1 relance + 1 escalade
    # L'escalade est bien envoyée au Responsable, pas au candidat.
    destinataires = {message["to"] for message in smtp.messages}
    assert "responsable@smartcampus.tn" in destinataires


@pytest.mark.asyncio
async def test_route_relances_absente_traitee_comme_liste_vide(
    runner: ReminderRunner,
) -> None:
    """Une réponse 404 du core-backend est une liste vide, pas une erreur."""
    vues: list[httpx.Request] = []

    def repondre(request: httpx.Request) -> httpx.Response:
        vues.append(request)
        return httpx.Response(404, json={"detail": "route pas encore déployée"})

    transport = httpx.MockTransport(repondre)
    async with httpx.AsyncClient(transport=transport) as client:
        candidats = await runner._get_candidats(client, REQUETE)

    assert candidats == []
    assert len(vues) == 1
    assert vues[0].url.path.endswith("/internal/reminders/candidates")
    assert vues[0].headers["X-Internal-Token"] == "test-internal-token"


@pytest.mark.asyncio
async def test_erreur_reseau_du_core_est_degradee(runner: ReminderRunner, monkeypatch) -> None:
    """Un core-backend injoignable donne 0 relance sans faire échouer la job."""

    async def faux_get(client, request_id: str):
        raise httpx.ConnectError("core indisponible")

    monkeypatch.setattr(runner, "_get_candidats", faux_get)
    assert await runner.fetch_candidates(REQUETE) == []
