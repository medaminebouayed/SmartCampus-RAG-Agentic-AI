"""Compteurs Prometheus exposés sur `GET /metrics` (CONTRACTS.md §8).

Un registre dédié est utilisé afin de ne pas polluer le registre global de
`prometheus_client` et de rendre les tests reproductibles (aucune duplication
de collecteur lors des rechargements de module).

Série exposée (au minimum) :
* requêtes HTTP (compteur par méthode / chemin / statut) ;
* erreurs HTTP (compteur par code d'erreur) ;
* latence HTTP (histogramme) ;
* e-mails envoyés / ignorés (compteur par template, langue, résultat) ;
* accès idempotence (compteur de doublons détectés) ;
* relances (compteur par résultat : sent / duplicate / escalated / error).
"""

from __future__ import annotations

from fastapi import Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
)

# Registre isolé pour ce microservice.
REGISTRY = CollectorRegistry()

HTTP_REQUESTS = Counter(
    "notification_http_requests_total",
    "Nombre total de requêtes HTTP reçues par le service de notifications.",
    ["method", "path", "status"],
    registry=REGISTRY,
)

HTTP_ERRORS = Counter(
    "notification_http_errors_total",
    "Nombre total de réponses d'erreur, ventilées par code métier.",
    ["code", "path"],
    registry=REGISTRY,
)

HTTP_LATENCY = Histogram(
    "notification_http_request_duration_seconds",
    "Durée de traitement des requêtes HTTP, en secondes.",
    ["method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, float("inf")),
    registry=REGISTRY,
)

EMAILS = Counter(
    "notification_emails_total",
    "Résultats d'envoi d'e-mails (sent, skipped_duplicate, failed).",
    ["template", "language", "result"],
    registry=REGISTRY,
)

IDEMPOTENCY_HITS = Counter(
    "notification_idempotency_hits_total",
    "Nombre d'événements ignorés car déjà traités (clé Redis existante).",
    registry=REGISTRY,
)

REMINDERS = Counter(
    "notification_reminders_total",
    "Résultats de la job de relance agentique.",
    ["result"],
    registry=REGISTRY,
)


def render_metrics() -> Response:
    """Sérialise le registre au format Prometheus (texte brut UTF-8)."""
    return Response(content=generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)
