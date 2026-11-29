# -*- coding: utf-8 -*-
"""Tests de contrat *statiques* : ils vérifient que la source de vérité et la
topologie restent cohérentes, sans démarrer aucun service.

Ils échouent notamment si :
  - un rôle « Administrateur »/A réapparaît dans le backend ;
  - une route ou un champ du contrat inter-services disparaît de CONTRACTS.md ;
  - un service de la topologie Docker/Kubernetes est supprimé par erreur.
"""

from __future__ import annotations

import re
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
CONTRAT = (RACINE / "docs" / "CONTRACTS.md").read_text(encoding="utf-8")
COMPOSE = (RACINE / "docker-compose.yml").read_text(encoding="utf-8")
KUSTOM = (RACINE / "deploy" / "kubernetes" / "kustomization.yaml").read_text(encoding="utf-8")


def test_roles_sont_trois_acteurs_plus_visiteur() -> None:
    """Les codes V/C/E/R doivent être documentés, jamais A pour Administrateur."""
    for code in ("Visiteur", "Candidat", "Enseignant", "Responsable"):
        assert code in CONTRAT, f"Acteur {code} absent du contrat"
    assert "Il n'existe **aucun** rôle `A`" in CONTRAT
    # Le catalogue API livré ne doit plus présenter A comme rôle actif.
    catalogue = RACINE / "API_DOCUMENTATION.md"
    if catalogue.exists():
        source_catalogue = catalogue.read_text(encoding="utf-8", errors="ignore")
        assert "`A`" not in source_catalogue, "Rôle A réapparu dans API_DOCUMENTATION.md"
        assert "**Administrateur**" not in source_catalogue, "Administrateur réapparu dans le catalogue API"
    # Le backend ne doit pas redéfinir un rôle A / Administrateur.
    modeles = RACINE / "services" / "core-backend" / "app" / "db" / "models.py"
    if modeles.exists():
        source = modeles.read_text(encoding="utf-8", errors="ignore")
        assert not re.search(r"\bA\s*=\s*[\"']A[\"']", source), "Rôle A réapparu dans RoleEnum"


def test_champs_obligatoires_du_contrat_structured_upsert() -> None:
    """Le contrat document → tables doit rester complet."""
    for champ in (
        "document_id", "source_url", "etablissement", "entities", "entity_type",
        "match", "data", "confidence", "evidence", "skipped_low_confidence", "audit_id",
    ):
        assert champ in CONTRAT, f"Champ {champ} manquant dans CONTRACTS.md"
    for entite in ("formation", "tarif", "specialite", "programme", "matiere", "equivalence", "faq"):
        assert entite in CONTRAT, f"Type d'entité {entite} manquant"


def test_contrat_rag_expose_les_diagnostics() -> None:
    """Le mode explain doit rester dans le contrat (évaluation des branches)."""
    for cle in ("answer", "sources", "route", "grounded", "reflection", "branches", "latency_ms"):
        assert cle in CONTRAT, f"Clé RAG {cle} manquante"
    assert "explain=true" in CONTRAT


def test_topologie_compose_contient_les_six_services() -> None:
    """Aucun service applicatif ne doit manquer à la topologie."""
    pour: list[str] = [
        "frontend:", "core-backend:", "ai-agent-service:", "rag-service:",
        "notification-service:", "ingestion-worker:",
    ]
    for service in pour:
        assert service in COMPOSE, f"Service {service} absent de docker-compose.yml"
    for infra in ("postgres:", "redis:", "minio:", "qdrant:", "neo4j:", "ollama:"):
        assert infra in COMPOSE, f"Infra {infra} absente"


def test_kustomize_inclut_les_nouveaux_services() -> None:
    """Les manifests RAG, notification et ingestion doivent être applicables."""
    for ressource in (
        "rag-deployment.yaml", "notification-deployment.yaml",
        "ingestion-cronjob.yaml", "ollama-deployment.yaml", "network-policies.yaml",
    ):
        assert ressource in KUSTOM, f"Ressource {ressource} absente du kustomization"


def test_aucune_adresse_de_passerelle_en_hardcode_dans_les_secrets() -> None:
    """Le template de secrets ne doit pas contenir de vrai secret."""
    secret = (RACINE / "deploy" / "kubernetes" / "secret.example.yaml").read_text(encoding="utf-8")
    assert "replace" in secret.lower(), "Le template de secret doit contenir des placeholders"
