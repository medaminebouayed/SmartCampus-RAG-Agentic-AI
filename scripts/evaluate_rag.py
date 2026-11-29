#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Benchmark reproductible du service RAG sur un golden set JSONL.

Métriques calculées ici (sans dépendance externe) :
  - intent accuracy : route prédite == route attendue ;
  - grounded rate : réponses sourcées quand une source est attendue ;
  - refus correct : aucune affirmation inventée hors corpus ;
  - domain recall : au moins une source du domaine attendu ;
  - latence p50 / p95.

Les métriques nécessitant un judge LLM (faithfulness, answer relevance) sont
laissées au rapport `docs/EVALUATION.md` : le script imprime les champs bruts
nécessaires pour les renseigner à la main ou via un judge externe.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

RACINE = Path(__file__).resolve().parents[1]
GOLDEN_PAR_DEFAUT = RACINE / "tests" / "evaluation" / "golden_questions.jsonl"


def appeler_rag(base_url: str, question: dict[str, Any], ablate: str | None, timeout: int) -> dict:
    """Envoie une question au endpoint /rag/query et retourne la réponse JSON."""
    corps: dict[str, Any] = {
        "query": question["question"],
        "language": question.get("language", "fr"),
        "top_k": int(question.get("top_k", 6)),
        "explain": True,
    }
    if ablate:
        # Le rag-service ignore ce champ s'il n'implémente pas l'ablation :
        # le script signale alors que la configuration manuelle est nécessaire.
        corps["ablate"] = ablate
    requete = urllib.request.Request(
        base_url.rstrip("/") + "/rag/query",
        data=json.dumps(corps).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(requete, timeout=timeout) as reponse:
        return json.loads(reponse.read().decode("utf-8"))


def charger_golden(chemin: Path) -> list[dict[str, Any]]:
    """Lit le jeu de référence JSONL (une question par ligne)."""
    if not chemin.exists():
        raise SystemExit(f"Golden set introuvable : {chemin}")
    resultats: list[dict[str, Any]] = []
    for numero, ligne in enumerate(chemin.read_text(encoding="utf-8").splitlines(), 1):
        if not ligne.strip():
            continue
        try:
            resultats.append(json.loads(ligne))
        except json.JSONDecodeError as exc:
            raise SystemExit(f"Ligne {numero} invalide dans {chemin}: {exc}") from exc
    return resultats


def pourcentage(numerateur: int, denominateur: int) -> str:
    """Formate un ratio en pourcentage lisible."""
    return f"{(100.0 * numerateur / denominateur) if denominateur else 0:.1f}%"


def main() -> int:
    """Point d'entrée CLI."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:8002")
    parser.add_argument("--golden", default=str(GOLDEN_PAR_DEFAUT))
    parser.add_argument(
        "--ablate",
        default=None,
        help="marqueur de benchmark transmis au service (ignoré s'il n'est pas implémenté)",
    )
    parser.add_argument("--timeout", type=int, default=60)
    args = parser.parse_args()

    golden = charger_golden(Path(args.golden))
    intent_ok = 0
    grounded_ok = 0
    refus_ok = 0
    domaine_ok = 0
    latences: list[float] = []
    lignes = [
        "| id | langue | route attendue | route obtenue | sources | grounded | latence |",
        "|---|---|---|---|---:|---|---:|",
    ]

    for cas in golden:
        try:
            rep = appeler_rag(args.base_url, cas, args.ablate, args.timeout)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            print(f"ERREUR {cas.get('id')}: {exc}", file=sys.stderr)
            continue
        route_attendue = cas.get("intent")
        route = rep.get("route", "?")
        sources = rep.get("sources", []) or []
        grounded = bool(rep.get("grounded"))
        latence = float(rep.get("latency_ms", 0) or 0)
        latences.append(latence)

        if route_attendue is None or route == route_attendue:
            intent_ok += 1
        hors_corpus = bool(cas.get("expect_refusal", False))
        if hors_corpus:
            # Un refus correct = grounded False ou réponse explicite sans source.
            if not sources and (not grounded or "introuvable" in str(rep.get("answer", "")).lower()):
                refus_ok += 1
        elif grounded and sources:
            grounded_ok += 1
        domaines_attendus = set(cas.get("expected_source_domains", []))
        if domaines_attendus and any(
            any(d in str(src.get("url", "")) for d in domaines_attendus) for src in sources
        ):
            domaine_ok += 1
        elif not domaines_attendus:
            domaine_ok += 1
        lignes.append(
            f"| {cas.get('id')} | {cas.get('language', 'fr')} | {route_attendue or '—'} | "
            f"{route} | {len(sources)} | {grounded} | {latence:.0f} |"
        )

    total = len(golden)
    latences_triees = sorted(latences)
    p50 = statistics.median(latences_triees) if latences_triees else 0
    p95 = latences_triees[min(len(latences_triees) - 1, int(0.95 * len(latences_triees)))] if latences_triees else 0
    nb_refus = sum(1 for c in golden if c.get("expect_refusal"))
    nb_sources = total - nb_refus

    print("\n".join(lignes))
    print()
    print("| Métrique | Résultat |")
    print("|---|---:|")
    print(f"| Intent accuracy | {pourcentage(intent_ok, total)} |")
    print(f"| Grounded rate | {pourcentage(grounded_ok, nb_sources)} |")
    print(f"| Refus hors corpus | {pourcentage(refus_ok, nb_refus)} |")
    print(f"| Domain recall | {pourcentage(domaine_ok, total)} |")
    print(f"| Latence p50 / p95 | {p50:.0f} / {p95:.0f} ms |")
    if args.ablate:
        print(
            f"\nMarqueur envoyé : {args.ablate} "
            "(vérifier dans `branches` que le service l'a réellement appliqué)."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
