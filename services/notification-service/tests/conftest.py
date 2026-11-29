"""Fixtures partagées : configuration de test, faux SMTP, faux Redis, client HTTP.

Important : les variables d'environnement sont positionnées **avant** l'import
de `app.main`, car `app.core.config.settings` est un singleton évalué à
l'import. Ainsi les tests ne dépendent jamais du `.env` du développeur.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

# Racine du microservice : permet d'exécuter pytest depuis n'importe quel dossier.
RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))

# Configuration déterministe et sans secret réel.
os.environ["INTERNAL_SERVICE_TOKEN"] = "test-internal-token"
os.environ["SMTP_HOST"] = "smtp.test.local"
os.environ["SMTP_PORT"] = "587"
os.environ["SMTP_USER"] = "test@smartcampus.tn"
os.environ["SMTP_PASSWORD"] = "test-password"
os.environ["SMTP_FROM_EMAIL"] = "no-reply@smartcampus.tn"
os.environ["SMTP_FROM_NAME"] = "SmartCampus Tests"
os.environ["REDIS_URL"] = "redis://127.0.0.1:6379/15"
os.environ["SMTP_MAX_RETRIES"] = "2"
os.environ["SMTP_RETRY_BASE_SECONDS"] = "0.001"
os.environ["SMTP_RETRY_MAX_SECONDS"] = "0.002"
os.environ["SMTP_PROBE_ON_READY"] = "true"
os.environ["LOG_LEVEL"] = "WARNING"

from app.core.config import get_settings
from app.core.errors import redis_indisponible
from app.main import (
    app,
    get_reminder_runner,
    get_service,
    get_store,
    get_transport,
)
from app.service import NotificationService, ReminderRunner

ENTETES_INTERNES = {"X-Internal-Token": "test-internal-token"}


class FakeSMTPTransport:
    """Transport SMTP en mémoire : enregistre les messages, simule des pannes."""

    def __init__(self) -> None:
        self.messages: list[dict[str, str]] = []
        self.attempts = 0
        self.fail_times = 0        # nombre de premières tentatives qui échouent
        self.probe_error: Exception | None = None
        self.closed = False

    async def send(self, *, to: str, subject: str, body: str, request_id: str) -> str:
        self.attempts += 1
        if self.attempts <= self.fail_times:
            # OSError fait partie des erreurs réessayées par le transport réel.
            raise ConnectionError("panne SMTP simulée")
        self.messages.append(
            {"to": to, "subject": subject, "body": body, "request_id": request_id}
        )
        return f"<fake-{len(self.messages)}@smartcampus.tn>"

    async def probe(self) -> None:
        if self.probe_error is not None:
            raise self.probe_error

    def check_configuration(self) -> None:
        """Configuration toujours valide dans les tests (aucune action)."""

    async def close(self) -> None:
        self.closed = True


class FakeIdempotencyStore:
    """Stockage d'idempotence en mémoire, avec les mêmes sémantiques que Redis."""

    def __init__(self) -> None:
        self.keys: dict[str, str] = {}
        self.fail_claim = False
        self.fail_ping = False

    async def claim(self, key: str) -> bool:
        if self.fail_claim:
            raise redis_indisponible("Redis simulé en panne")
        if key in self.keys:
            return False
        self.keys[key] = "processing"
        return True

    async def get(self, key: str) -> str | None:
        return self.keys.get(key)

    async def mark(self, key: str, status: str) -> None:
        self.keys[key] = status

    async def release(self, key: str) -> None:
        self.keys.pop(key, None)

    async def ping(self) -> None:
        if self.fail_ping:
            raise redis_indisponible("PING Redis simulé en échec")


@pytest.fixture
def config():
    """Configuration de test (singleton déjà chargé avec l'env ci-dessus)."""
    return get_settings()


@pytest.fixture
def smtp() -> FakeSMTPTransport:
    """Transport SMTP simulé, remplaçable via `app.dependency_overrides`."""
    return FakeSMTPTransport()


@pytest.fixture
def store() -> FakeIdempotencyStore:
    """Store d'idempotence simulé."""
    return FakeIdempotencyStore()


@pytest.fixture
def service(config, smtp, store) -> NotificationService:
    """Service métier câblé sur les fakes (aucun réseau)."""
    return NotificationService(config, smtp, store)


@pytest.fixture
def runner(config, service) -> ReminderRunner:
    """Orchestrateur de relances câblé sur le service simulé."""
    return ReminderRunner(config, service)


@pytest.fixture
def client(smtp, store, service, runner):
    """Client HTTP FastAPI avec surcharge des dépendances externes."""
    with TestClient(app) as test_client:
        overrides: dict[Any, Any] = {
            get_transport: lambda: smtp,
            get_store: lambda: store,
            get_service: lambda: service,
            get_reminder_runner: lambda: runner,
        }
        test_client.app.dependency_overrides.update(overrides)
        try:
            yield test_client
        finally:
            test_client.app.dependency_overrides.clear()
