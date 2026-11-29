"""Tests HTTP de l'API FastAPI : contrat §6, erreurs §7, healthchecks §8.

Le client HTTP est fourni par la fixture `client` : SMTP et Redis sont simulés,
donc ces tests ne nécessitent aucun service externe.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.conftest import ENTETES_INTERNES

EMAIL_VALIDE = {
    "to": "amina@example.tn",
    "template": "otp",
    "context": {"code": "123456", "prenom": "Amina"},
    "language": "fr",
}


def test_liveness_sans_dependance(client: TestClient) -> None:
    """Le liveness doit répondre UP même si SMTP/Redis sont en panne."""
    reponse = client.get("/health/live")
    assert reponse.status_code == 200
    assert reponse.json() == {"status": "UP", "service": "notification-service"}
    assert "X-Request-Id" in reponse.headers


def test_readiness_avec_dependances_saines(client: TestClient) -> None:
    """Sonde réelle (simulée ici) SMTP + Redis : statut READY."""
    reponse = client.get("/health/ready")
    assert reponse.status_code == 200
    corps = reponse.json()
    assert corps["status"] == "READY"
    assert corps["smtp"] == "CONNECTED"
    assert corps["redis"] == "CONNECTED"


def test_readiness_smtp_en_panne_donne_503(client: TestClient, smtp) -> None:
    """Une sonde SMTP échouée produit l'enveloppe d'erreur standard."""
    smtp.probe_error = ConnectionError("SMTP down")
    reponse = client.get("/health/ready")
    assert reponse.status_code == 503
    erreur = reponse.json()["error"]
    assert erreur["code"] == "NOTIF_002"
    assert erreur["request_id"].startswith("req_")


def test_readiness_redis_en_panne_donne_503(client: TestClient, store) -> None:
    """Un PING Redis échoué produit lui aussi un 503 standard."""
    store.fail_ping = True
    reponse = client.get("/health/ready")
    assert reponse.status_code == 503
    assert reponse.json()["error"]["code"] == "NOTIF_003"


def test_email_sans_jeton_est_refuse(client: TestClient) -> None:
    """Toute route /internal/* exige X-Internal-Token (401 si absent)."""
    reponse = client.post("/internal/email", json=EMAIL_VALIDE)
    assert reponse.status_code == 401
    assert reponse.json()["error"]["code"] == "AUTH_001"


def test_email_avec_mauvais_jeton_est_refuse(client: TestClient) -> None:
    """Un jeton invalide est rejeté avec AUTH_004."""
    reponse = client.post(
        "/internal/email", json=EMAIL_VALIDE,
        headers={"X-Internal-Token": "mauvais-jeton"},
    )
    assert reponse.status_code == 403
    assert reponse.json()["error"]["code"] == "AUTH_004"


def test_envoi_email_conforme_au_contrat(client: TestClient, smtp) -> None:
    """POST /internal/email renvoie le statut et trace le request_id."""
    reponse = client.post("/internal/email", json=EMAIL_VALIDE, headers=ENTETES_INTERNES)
    assert reponse.status_code == 200
    corps = reponse.json()
    assert corps["status"] == "sent"
    assert corps["to"] == "amina@example.tn"
    assert corps["template"] == "otp"
    assert corps["language"] == "fr"
    assert reponse.headers["X-Request-Id"].startswith("req_")
    assert len(smtp.messages) == 1
    assert smtp.messages[0]["request_id"] == reponse.headers["X-Request-Id"]


def test_alias_rdv_est_accepte(client: TestClient, smtp) -> None:
    """Le contrat §6 nomme le modèle `rdv` : l'alias doit fonctionner."""
    reponse = client.post(
        "/internal/email",
        json={**EMAIL_VALIDE, "template": "rdv", "language": "arabizi"},
        headers=ENTETES_INTERNES,
    )
    assert reponse.status_code == 200
    assert reponse.json()["template"] == "rappel_rdv"
    assert len(smtp.messages) == 1


def test_template_inconnu_donne_400_standard(client: TestClient) -> None:
    """Erreur métier NOTIF_001 dans l'enveloppe §7."""
    reponse = client.post(
        "/internal/email", json={**EMAIL_VALIDE, "template": "inconnu"},
        headers=ENTETES_INTERNES,
    )
    assert reponse.status_code == 400
    erreur = reponse.json()["error"]
    assert erreur["code"] == "NOTIF_001"
    assert {"code", "message", "details", "timestamp", "request_id"} <= set(erreur)


def test_validation_donne_422_standard(client: TestClient) -> None:
    """Pydantic est converti en VALIDATION_FAILED, pas en traceback."""
    reponse = client.post(
        "/internal/email", json={**EMAIL_VALIDE, "to": "pas-un-email"},
        headers=ENTETES_INTERNES,
    )
    assert reponse.status_code == 422
    erreur = reponse.json()["error"]
    assert erreur["code"] == "VALIDATION_FAILED"
    assert isinstance(erreur["details"], list)
    assert erreur["details"][0]["field"] == "to"


def test_relances_retournent_les_compteurs_du_contrat(client: TestClient, runner, monkeypatch) -> None:
    """La réponse contient au minimum `sent` et `escalated`."""

    async def sans_candidat(request_id: str) -> list:
        return []

    monkeypatch.setattr(runner, "fetch_candidates", sans_candidat)
    reponse = client.post("/internal/reminders/run", headers=ENTETES_INTERNES)
    assert reponse.status_code == 200
    corps = reponse.json()
    assert corps["sent"] == 0
    assert corps["escalated"] == 0
    assert corps["candidates"] == 0


def test_relances_exigent_aussi_le_jeton(client: TestClient) -> None:
    """La job de relances est interne au même titre que l'envoi d'e-mail."""
    reponse = client.post("/internal/reminders/run")
    assert reponse.status_code == 401
    assert reponse.json()["error"]["code"] == "AUTH_001"


def test_metrics_prometheus(client: TestClient) -> None:
    """Le endpoint /metrics expose requêtes, erreurs et latence."""
    reponse = client.get("/metrics")
    assert reponse.status_code == 200
    corps = reponse.text
    assert "notification_http_requests_total" in corps
    assert "notification_http_request_duration_seconds" in corps
    assert "notification_emails_total" in corps
