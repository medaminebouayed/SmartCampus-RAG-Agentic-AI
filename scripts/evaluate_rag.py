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

`--workers` parallélise les appels HTTP ; le service applique chaque ablation
par requête, donc plusieurs configurations peuvent être mesurées sans redémarrage.
"""

from __future__ import annotations

import argparse
import concurrent.futures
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
        # Le rag-service applique l'ablation à la requête courante et la trace
        # dans `branches.ablation` quand `explain=true`.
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


# Marqueurs d'abstention acceptés pour un cas hors corpus. Une réponse qui les
# contient ne présente aucun fait comme vérifié.
_MARQUEURS_ABSTENTION = (
    "introuvable",
    "pas disponible",
    "non disponible",
    "aucune information",
    "je ne trouve",
    "n'ai pas trouvé",
    "pas trouvé",
)


def est_refus_explicite(answer: str, invention_ok: bool | None) -> bool:
    """Vrai si la réponse s'abstient explicitement et n'invente rien.

    Utilisé par le benchmark et par ``scripts/aggregate_eval.py`` pour
    recalculer la métrique sur des blocs plus anciens qui ne stockaient pas
    encore le champ ``refus_explicite_ok``.
    """
    texte = str(answer or "").lower()
    return bool(
        any(marqueur in texte for marqueur in _MARQUEURS_ABSTENTION)
        and invention_ok is not False
    )


def analyser_cas(
    cas: dict[str, Any], base_url: str, ablate: str | None, timeout: int
) -> dict[str, Any]:
    """Appelle le RAG pour un cas et calcule ses indicateurs binaires."""
    diagnostic: dict[str, Any] = {
        "id": cas.get("id"),
        "language": cas.get("language", "fr"),
        "route_attendue": cas.get("intent"),
        "route": "?",
        "sources": 0,
        "grounded": False,
        "latence": 0.0,
        "erreur": None,
        "intent_ok": False,
        "refus_ok": False,
        "domaine_ok": False,
        "ablation_ok": False,
        # Vérifie qu'aucune chaîne interdite (valeur inventée, secret) ne
        # figure dans la réponse. Champ additif : les anciens JSONL sans ce
        # champ restent agrégeables.
        "invention_ok": None,
        "refus_explicite_ok": None,
        "answer": "",
        "attend_refus": bool(cas.get("expect_refusal", False)),
    }
    try:
        reponse = appeler_rag(base_url, cas, ablate, timeout)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        diagnostic["erreur"] = str(exc)
        return diagnostic

    route_attendue = cas.get("intent")
    route = reponse.get("route", "?")
    sources = reponse.get("sources", []) or []
    grounded = bool(reponse.get("grounded"))
    diagnostic["route"] = route
    diagnostic["sources"] = len(sources)
    diagnostic["grounded"] = grounded
    diagnostic["latence"] = float(reponse.get("latency_ms", 0) or 0)
    diagnostic["intent_ok"] = route_attendue is None or route == route_attendue

    reponse_texte = str(reponse.get("answer", "") or "")
    interdits = [str(valeur) for valeur in cas.get("answer_must_not_include", [])]
    diagnostic["invention_ok"] = not any(
        interdit.lower() in reponse_texte.lower() for interdit in interdits if interdit
    )
    # Extrait conservé pour l'audit de la soutenance (réponses publiques).
    diagnostic["answer"] = reponse_texte[:600]

    # Refus explicite : sur un cas hors corpus, la réponse doit s'abstenir
    # (« introuvable », « non disponible »...) sans affirmer de fait interdit.
    # Distinct du refus strict (`not sources`) : une réponse peut citer des
    # sources puis conclure à l'absence d'information. On mesure les deux.
    if cas.get("expect_refusal", False):
        diagnostic["refus_explicite_ok"] = est_refus_explicite(
            reponse_texte, diagnostic["invention_ok"]
        )
    else:
        diagnostic["refus_explicite_ok"] = None

    if cas.get("expect_refusal", False):
        diagnostic["refus_ok"] = not sources and (
            not grounded or "introuvable" in str(reponse.get("answer", "")).lower()
        )
    else:
        diagnostic["refus_ok"] = False

    domaines_attendus = set(cas.get("expected_source_domains", []))
    diagnostic["domaine_ok"] = not domaines_attendus or any(
        any(domaine in str(source.get("url", "")) for domaine in domaines_attendus)
        for source in sources
    )

    if ablate:
        attendu = {part.strip() for part in ablate.split(",") if part.strip()}
        observe = set((reponse.get("branches") or {}).get("ablation") or [])
        diagnostic["ablation_ok"] = bool(attendu and attendu <= observe)
    return diagnostic


def main() -> int:
    """Point d'entrée CLI."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:8002")
    parser.add_argument("--golden", default=str(GOLDEN_PAR_DEFAUT))
    parser.add_argument(
        "--ablate",
        default=None,
        help="ablation demandée à la requête, par exemple no_reranker,no_self_rag",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="nombre d'appels HTTP concurrents (1 par défaut, 2 recommandé sur GPU unique)",
    )
    parser.add_argument(
        "--offset",
        type=int,
        default=0,
        help="premier cas du golden set à exécuter (0 = début)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="nombre de cas à exécuter (0 = tous), utile pour un rapide contrôle",
    )
    parser.add_argument(
        "--jsonl",
        default=None,
        help="fichier JSONL de sortie des diagnostics (utile pour agréger plusieurs blocs)",
    )
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()

    if args.workers < 1:
        raise SystemExit("--workers doit être >= 1")
    if args.offset < 0:
        raise SystemExit("--offset doit être >= 0")
    if args.limit < 0:
        raise SystemExit("--limit doit être >= 0")

    golden = charger_golden(Path(args.golden))
    fin = args.offset + args.limit if args.limit else None
    cas_a_executer = golden[args.offset : fin]
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as executor:
        diagnostics = list(
            executor.map(
                lambda cas: analyser_cas(cas, args.base_url, args.ablate, args.timeout),
                cas_a_executer,
            )
        )

    if args.jsonl:
        destination = Path(args.jsonl)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("w", encoding="utf-8") as handle:
            for diagnostic in diagnostics:
                handle.write(json.dumps(diagnostic, ensure_ascii=False) + "\n")

    intent_ok = grounded_ok = refus_ok = domaine_ok = ablation_ok = 0
    invention_ok = invention_total = 0
    latences: list[float] = []
    lignes = [
        "| id | langue | route attendue | route obtenue | sources | grounded | latence |",
        "|---|---|---|---|---:|---|---:|",
    ]
    for diagnostic in diagnostics:
        if diagnostic["erreur"]:
            print(f"ERREUR {diagnostic['id']}: {diagnostic['erreur']}", file=sys.stderr)
            continue
        intent_ok += int(diagnostic["intent_ok"])
        refus_ok += int(diagnostic["refus_ok"])
        ablation_ok += int(diagnostic["ablation_ok"])
        if diagnostic.get("invention_ok") is not None:
            invention_ok += int(bool(diagnostic["invention_ok"]))
            invention_total += 1
        latences.append(diagnostic["latence"])
        if not diagnostic["attend_refus"]:
            # Domain recall et groundedness ne concernent que les cas avec source.
            domaine_ok += int(diagnostic["domaine_ok"])
            grounded_ok += int(bool(diagnostic["grounded"] and diagnostic["sources"]))
        lignes.append(
            f"| {diagnostic['id']} | {diagnostic['language']} | "
            f"{diagnostic['route_attendue'] or '—'} | {diagnostic['route']} | "
            f"{diagnostic['sources']} | {diagnostic['grounded']} | "
            f"{diagnostic['latence']:.0f} |"
        )

    total = len(cas_a_executer)
    latences_triees = sorted(latences)
    p50 = statistics.median(latences_triees) if latences_triees else 0
    p95 = latences_triees[min(len(latences_triees) - 1, int(0.95 * len(latences_triees)))] if latences_triees else 0
    nb_refus = sum(1 for cas in cas_a_executer if cas.get("expect_refusal", False))
    nb_sources = total - nb_refus

    print("\n".join(lignes))
    print()
    print(f"# cas={total}, offset={args.offset}, workers={args.workers}, reponses={len(latences)}")
    print("| Métrique | Résultat |")
    print("|---|---:|")
    print(f"| Intent accuracy | {pourcentage(intent_ok, total)} |")
    print(f"| Grounded rate | {pourcentage(grounded_ok, nb_sources)} |")
    print(f"| Refus hors corpus | {pourcentage(refus_ok, nb_refus)} |")
    print(f"| Domain recall | {pourcentage(domaine_ok, nb_sources)} |")
    print(f"| Latence p50 / p95 | {p50:.0f} / {p95:.0f} ms |")
    if invention_total:
        print(
            f"| Chaînes interdites absentes | "
            f"{pourcentage(invention_ok, invention_total)} "
            f"({invention_total} cas vérifiés) |"
        )
    if args.ablate:
        print(
            f"\nAblation appliquée et tracée : {args.ablate} "
            f"({ablation_ok}/{total} réponses)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
