#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Génère deux documents de référence à partir de l'état réel du dépôt.

1. ``docs/FILE_MANIFEST.md`` : description de CHAQUE fichier du projet.
2. ``docs/DATA_SOURCES.md`` : inventaire des URL/documents réellement ingérés,
   lu depuis le manifest JSONL produit par le crawler (provenance des citations).

Le script est volontairement sans dépendance externe : il peut être exécuté
avant même que les services ne soient démarrés.
"""

from __future__ import annotations

import collections
import datetime as dt
import json
import os
from pathlib import Path
from typing import Iterable

RACINE = Path(__file__).resolve().parents[1]
DOCS = RACINE / "docs"

# Dossiers qui ne font pas partie du code source livré (générés / caches).
EXCLUS: set[str] = {
    ".git", ".next", "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache",
    "dist", "build", ".venv", "venv", ".idea", ".vscode", ".turbo", "coverage",
    # Données générées par l'ingestion et configuration locale : ni l'une ni
    # l'autre ne fait partie du code source livré.
    "data", ".env",
}

# Description par préfixe de chemin : une ligne par fichier, lisible par un humain.
REGLES: list[tuple[str, str]] = [
    ("README.md", "Point d'entrée : vision, acteurs, démarrage, liens vers la doc."),
    ("docs/CONTRACTS.md", "Source de vérité des formats inter-services (V/C/E/R)."),
    ("docs/API.md", "Catalogue des routes, rôles, DTO et codes d'erreur."),
    ("docs/ARCHITECTURE.md", "Services, réseaux, flux document → tables, ADR."),
    ("docs/RAG_ARCHITECTURE.md", "Ensemble RAG : dense, BM25, graphe, SQL, CRAG, Self-RAG."),
    ("docs/DEPLOYMENT.md", "Docker, Kubernetes, TLS, sauvegardes, secrets."),
    ("docs/EVALUATION.md", "Protocole et métriques du benchmark (ablation incluse)."),
    ("docs/EVALUATION_RESULTS.md", "Résultats mesurés : environnement GPU, métriques et ablations."),
    ("docs/LEARNING_GUIDE.md", "Parcours d'apprentissage et concepts par dossier."),
    ("docs/RUNBOOK.md", "Exploitation, incidents et démo de soutenance."),
    ("docs/FILE_MANIFEST.md", "Ce fichier : description générée de chaque fichier."),
    ("docs/DATA_SOURCES.md", "Inventaire généré des sources officielles ingérées."),
    ("scripts/generate_docs.py", "Générateur de ce manifeste et de l'inventaire des sources."),
    ("scripts/evaluate_rag.py", "Benchmark reproductible du RAG sur un golden set."),
    ("scripts/aggregate_eval.py", "Agrégation des blocs JSONL du benchmark en tableau Markdown."),
    ("scripts/smoke.py", "Test de fumée : health de tous les services + contrat RAG."),
    ("deploy/nginx/nginx.conf", "Config Nginx : logs JSON, zones de rate limiting, gzip."),
    ("deploy/nginx/conf.d/default.conf", "Routes publiques : /, /api, /ws/chat, blocage /internal."),
    ("deploy/kubernetes/secret.example.yaml", "Modèle de Secret (placeholders), exclu de Kustomize ; secret réel créé hors dépôt."),
    ("deploy/kubernetes/", "Manifests Kustomize : services, réseau, PVC, HPA, CronJob, Ingress."),
    ("services/frontend/", "Application Next.js 15 / React 19 / TypeScript (design 2i2s)."),
    ("services/core-backend/", "API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO."),
    ("services/ai-agent-service/", "Superviseur LangGraph : dialectes, voix, streaming, outils."),
    ("services/rag-service/", "RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG."),
    ("services/notification-service/", "Emails/OTP/relances multilingues, idempotence Redis."),
    ("services/data-pipeline/", "Crawler poli, extraction, chunking, structuration, publication."),
    ("ml-fine-tuning/", "Matériel optionnel : NON utilisé dans cette version (pas de fine-tuning)."),
    ("tests/", "Tests de contrat et de fumée inter-services."),
    (".env.example", "Template de configuration (placeholders uniquement)."),
    (".gitignore", "Fichiers exclus du dépôt (secrets, données générées, caches)."),
    (".github/workflows/ci.yml", "CI GitHub Actions : YAML, contrats, 5 services, build Next.js, images Docker."),
    ("docker-compose.yml", "Topologie production : 6 services applicatifs + 6 infra."),
    ("docker-compose.override.yml", "Overrides de développement : exposition des ports."),
    ("Makefile", "Commandes : build, up, ingest, test, verify, k8s."),
    ("pdf_full_text.txt", "Extraction texte de l'énoncé PDF (référence des exigences)."),
    ("docx_full_text.txt", "Extraction texte du DOCX API/RBAC (référence des contrats)."),
    ("SmartCampus-ClassDiagram.jpg", "Diagramme de classes : 3 acteurs + visiteur."),
    ("SmartCampus.drawio", "Source éditable du diagramme de classes."),
]


def fichiers_source() -> Iterable[Path]:
    """Parcourt le dépôt en ignorant les dossiers générés."""
    for chemin in RACINE.rglob("*"):
        if not chemin.is_file():
            continue
        if any(part in EXCLUS for part in chemin.relative_to(RACINE).parts):
            continue
        yield chemin


def decrire(rel: str) -> str:
    """Retourne une description lisible pour un chemin relatif."""
    for prefixe, description in REGLES:
        if rel == prefixe or rel.startswith(prefixe):
            return description
    if rel.endswith(".py"):
        return "Module Python : voir le docstring en tête de fichier pour le détail."
    if rel.endswith((".ts", ".tsx")):
        return "Module TypeScript/React : voir les commentaires en tête de fichier."
    if rel.endswith((".yaml", ".yml")):
        return "Configuration YAML (Docker/Kubernetes/CI) : commentaires inline en français."
    if rel.endswith(".md"):
        return "Documentation complémentaire du service ou du dossier."
    if rel.endswith(".jsonl"):
        return "Données JSONL (golden set ou provenance d'ingestion)."
    if rel.endswith((".jpg", ".jpeg", ".png", ".svg")):
        return "Ressource visuelle de référence (diagramme / design)."
    if rel.endswith((".pdf", ".docx")):
        return "Document source officiel fourni avec le projet."
    return "Fichier de configuration ou données du projet."


def generer_manifest() -> None:
    """Écrit docs/FILE_MANIFEST.md avec un ligne par fichier."""
    lignes = [
        "# Manifeste des fichiers — SmartCampus AI",
        "",
        "> Généré automatiquement par `scripts/generate_docs.py` (`make docs`).",
        "> Chaque fichier du dépôt figure ci-dessous avec son rôle et sa taille.",
        "",
        "| Fichier | Lignes | Rôle |",
        "|---|---:|---|",
    ]
    total_lignes = 0
    total_fichiers = 0
    for chemin in sorted(fichiers_source(), key=lambda p: str(p.relative_to(RACINE)).lower()):
        rel = chemin.relative_to(RACINE).as_posix()
        if rel.startswith("docs/FILE_MANIFEST.md"):
            continue
        try:
            nb_lignes = sum(1 for _ in chemin.open("r", encoding="utf-8", errors="ignore"))
        except OSError:
            nb_lignes = 0
        total_lignes += nb_lignes
        total_fichiers += 1
        lignes.append(f"| `{rel}` | {nb_lignes} | {decrire(rel)} |")
    lignes += [
        "",
        f"**Total : {total_fichiers} fichiers, {total_lignes} lignes.**",
        "",
        "Les fichiers générés (`.next`, `node_modules`, `__pycache__`, `venv`, "
        "`dist`) sont exclus volontairement.",
        "",
    ]
    (DOCS / "FILE_MANIFEST.md").write_text("\n".join(lignes), encoding="utf-8")


def trouver_manifests() -> list[Path]:
    """Cherche le JSONL de provenance produit par le crawler."""
    candidats: list[Path] = []
    for motif in ("data/**/manifest*.jsonl", "**/scraped_data/**/manifest*.jsonl"):
        candidats.extend(RACINE.glob(motif))
    return sorted({p.resolve() for p in candidats})


def generer_sources() -> None:
    """Écrit docs/DATA_SOURCES.md depuis le manifest JSONL du crawler."""
    manifests = trouver_manifests()
    lignes = [
        "# Sources de données officielles ingérées",
        "",
        "> Généré par `scripts/generate_docs.py` à partir du manifest JSONL du crawler.",
        "> Ces URL sont les **seules** sources autorisées pour les réponses du RAG.",
        "",
    ]
    if not manifests:
        lignes += [
            "## État : corpus non encore ingéré",
            "",
            "Lancer `make ingest` pour télécharger et indexer les documents officiels.",
            "Le manifest sera alors écrit dans `data/scraped/manifest.jsonl`.",
            "",
            "Domaines autorisés (crawl récursif, robots.txt respecté, aucun média) :",
            "",
            "- https://www.iit.tn",
            "- https://www.isb.tn",
            "- https://www.2i2s.tn",
            "- https://nau.tn (apex canonique ; `www.nau.tn` a un certificat invalide)",
            "- https://www.isa.tn",
            "",
        ]
    else:
        enregistrements: list[dict] = []
        for manifest in manifests:
            for ligne in manifest.read_text(encoding="utf-8", errors="ignore").splitlines():
                if not ligne.strip():
                    continue
                try:
                    enregistrements.append(json.loads(ligne))
                except json.JSONDecodeError:
                    continue
        # Le crawler écrit une ligne par passage : un même document peut être
        # recensé plusieurs fois. On déduplique sur (URL, SHA-256) pour ne pas
        # annoncer un corpus plus gros qu'il ne l'est réellement.
        uniques: dict[tuple[str, str], dict] = {}
        for item in enregistrements:
            cle = (str(item.get("url", "")), str(item.get("sha256", "")))
            uniques.setdefault(cle, item)
        documents = list(uniques.values())
        par_domaine: dict[str, int] = collections.Counter()
        par_mime: dict[str, int] = collections.Counter()
        octets = 0
        for item in documents:
            url = str(item.get("url", ""))
            domaine = url.split("/")[2] if "://" in url else "inconnu"
            par_domaine[domaine] += 1
            par_mime[str(item.get("mime", "inconnu"))] += 1
            octets += int(item.get("bytes", 0) or 0)
        lignes += [
            f"Généré le {dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')}.",
            "",
            "> Ce manifest recense les documents **téléchargés par le crawler**. "
            "Il ne prouve pas à lui seul que chaque document a été découpé et "
            "indexé : l'état réel de l'index (PostgreSQL, Qdrant, Neo4j) se "
            "vérifie séparément (voir `docs/RUNBOOK.md`).",
            "",
            f"- Enregistrements de crawl lus : **{len(enregistrements)}**",
            f"- Documents uniques (URL + SHA-256) : **{len(documents)}**",
            f"- Volume des fichiers recensés : **{octets / 1024 / 1024:.1f} Mo**",
            f"- Fichiers manifest : {', '.join(str(p.relative_to(RACINE)) for p in manifests)}",
            "",
            "| Domaine | Documents uniques |",
            "|---|---:|",
        ]
        for domaine, compte in sorted(par_domaine.items()):
            lignes.append(f"| {domaine} | {compte} |")
        lignes += ["", "| Type MIME | Documents uniques |", "|---|---:|"]
        for mime, compte in sorted(par_mime.items()):
            lignes.append(f"| {mime} | {compte} |")
        lignes += ["", "| URL | Titre | SHA-256 (12) | Date |", "|---|---|---|---|"]
        for item in documents[:400]:
            url = str(item.get("url", ""))
            titre = str(item.get("title", "")).replace("|", "/")[:90]
            digest = str(item.get("sha256", ""))[:12]
            date = str(item.get("crawled_at", ""))[:19]
            lignes.append(f"| {url} | {titre} | `{digest}` | {date} |")
        if len(documents) > 400:
            lignes.append(f"| … | {len(documents) - 400} autres | | |")
        lignes.append("")
    (DOCS / "DATA_SOURCES.md").write_text("\n".join(lignes), encoding="utf-8")


def main() -> None:
    """Point d'entrée CLI."""
    DOCS.mkdir(parents=True, exist_ok=True)
    generer_manifest()
    generer_sources()
    print(f"Généré : {DOCS / 'FILE_MANIFEST.md'}")
    print(f"Généré : {DOCS / 'DATA_SOURCES.md'}")


if __name__ == "__main__":
    main()
