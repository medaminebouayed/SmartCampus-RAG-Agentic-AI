#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Agrège les blocs JSONL produits par ``scripts/evaluate_rag.py``.

Le benchmark complet est découpé en blocs de 10 cas (``--offset``/``--limit``)
pour qu'une interruption Docker ne perde pas toute la mesure. Ce script relit
tous les fichiers ``<passe>_<offset>.jsonl`` d'un dossier et imprime un tableau
Markdown prêt pour ``docs/EVALUATION_RESULTS.md``.

Usage :
    python scripts/aggregate_eval.py <dossier_jsonl> <resume.json>

Métriques :
  - intent : route prédite == route attendue, sur tous les cas (les erreurs de
    transport comptent comme des échecs) ;
  - grounded : réponse sourcée quand une source est attendue (les refus sont
    exclus du dénominateur) ;
  - refus : refus correct sur les cas ``expect_refusal`` ;
  - domain recall : au moins une source du domaine attendu, refus exclus ;
  - p50/p95 : latences des réponses exploitables ;
  - ablation : nombre de réponses où ``branches.ablation`` confirme l'ablation ;
  - chaînes interdites : ``answer_must_not_include`` absent de la réponse.
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

PASSES = ["baseline", "no_reranker", "no_self_rag", "no_reranker_no_self_rag"]


def pct(numerateur: int, denominateur: int) -> str:
    """Formate un ratio en pourcentage, sans division par zéro."""
    return f"{(100.0 * numerateur / denominateur) if denominateur else 0:.1f}%"


def charger_blocs(racine: Path, nom: str) -> list[dict]:
    """Lit tous les blocs JSONL d'une passe."""
    diagnostics: list[dict] = []
    for fichier in sorted(racine.glob(f"{nom}_*.jsonl")):
        for ligne in fichier.read_text(encoding="utf-8").splitlines():
            if ligne.strip():
                diagnostics.append(json.loads(ligne))
    return diagnostics


def main() -> int:
    """Point d'entrée CLI."""
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    racine = Path(sys.argv[1])
    sortie = Path(sys.argv[2])
    resume: dict[str, dict[str, object]] = {}
    inventions: dict[str, tuple[int, int]] = {}

    print("| Configuration | Intent | Grounded | Refus | Domain recall | p50 / p95 | Erreurs | Ablation |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|")

    for nom in PASSES:
        diagnostics = charger_blocs(racine, nom)
        if not diagnostics:
            print(f"| {nom} | — | — | — | — | — | — | — |")
            continue

        total = len(diagnostics)
        reussis = [d for d in diagnostics if not d.get("erreur")]
        nb_refus = sum(1 for d in diagnostics if d.get("attend_refus"))
        nb_sources = total - nb_refus

        intent = sum(1 for d in reussis if d.get("intent_ok")) / total
        grounded = sum(
            1
            for d in reussis
            if not d.get("attend_refus") and d.get("grounded") and d.get("sources")
        ) / nb_sources
        refus = sum(
            1 for d in reussis if d.get("attend_refus") and d.get("refus_ok")
        ) / nb_refus
        # Le domain recall ne s'applique qu'aux cas qui attendent une source :
        # compter les refus (domaines attendus vides) comme « domaine trouvé »
        # gonflerait artificiellement la métrique.
        domaine = sum(
            1 for d in reussis if not d.get("attend_refus") and d.get("domaine_ok")
        ) / nb_sources

        latences = sorted(float(d.get("latence") or 0) for d in reussis if d.get("latence"))
        p50 = statistics.median(latences) if latences else 0
        p95 = (
            latences[min(len(latences) - 1, round(0.95 * (len(latences) - 1)))]
            if latences
            else 0
        )

        ablation = sum(1 for d in reussis if d.get("ablation_ok"))
        verifies = [d for d in reussis if d.get("invention_ok") is not None]
        inventions[nom] = (
            sum(1 for d in verifies if d.get("invention_ok")),
            len(verifies),
        )
        erreurs = total - len(reussis)

        print(
            f"| {nom} | {pct(round(intent * total), total)} "
            f"| {pct(round(grounded * nb_sources), nb_sources)} "
            f"| {pct(round(refus * nb_refus), nb_refus)} "
            f"| {pct(round(domaine * nb_sources), nb_sources)} "
            f"| {p50:.0f} / {p95:.0f} ms | {erreurs} | {ablation}/{total} |"
        )
        resume[nom] = {
            "cas": total,
            "reponses": len(reussis),
            "intent_ok": intent,
            "grounded_ok": grounded,
            "refus_ok": refus,
            "domaine_ok": domaine,
            "p50_ms": p50,
            "p95_ms": p95,
            "erreurs": erreurs,
            "ablation_ok": ablation,
        }

    print("\n| Configuration | Chaînes interdites absentes | Couverture |")
    print("|---|---:|---:|")
    for nom in PASSES:
        ok, verifies = inventions.get(nom, (0, 0))
        print(f"| {nom} | {pct(ok, verifies)} | {verifies} cas |")
        if nom in resume:
            resume[nom]["invention_ok"] = ok
            resume[nom]["invention_cases"] = verifies

    sortie.write_text(json.dumps(resume, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nRésumé JSON : {sortie}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
