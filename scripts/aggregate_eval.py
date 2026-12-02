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

Le script imprime aussi, pour la passe complète, une ventilation par langue
(parité français / derja / arabizi) et la matrice de confusion du routeur.
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

# Réutilise la définition exacte du marqueur d'abstention du benchmark.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from evaluate_rag import est_refus_explicite  # noqa: E402

PASSES = ["baseline", "no_reranker", "no_self_rag", "no_reranker_no_self_rag"]


def pct(numerateur: int, denominateur: int) -> str:
    """Formate un ratio en pourcentage, sans division par zéro."""
    return f"{(100.0 * numerateur / denominateur) if denominateur else 0:.1f}%"


def pct_ou_tiret(numerateur: int, denominateur: int) -> str:
    """Comme ``pct`` mais affiche « — » quand la métrique n'a aucun cas."""
    return pct(numerateur, denominateur) if denominateur else "—"


def charger_blocs(racine: Path, nom: str) -> list[dict]:
    """Lit tous les blocs JSONL d'une passe."""
    diagnostics: list[dict] = []
    for fichier in sorted(racine.glob(f"{nom}_*.jsonl")):
        for ligne in fichier.read_text(encoding="utf-8").splitlines():
            if ligne.strip():
                diagnostics.append(json.loads(ligne))
    return diagnostics


def afficher_par_langue(diagnostics: list[dict]) -> None:
    """Ventile les métriques par langue pour vérifier la parité multilingue.

    La Derja et l'Arabizi ont peu de cas (13 au total) ; les pourcentages sont
    donc indicatifs et le nombre de cas est affiché pour éviter toute
    sur-interprétation.
    """
    print("\n| Langue | Cas | Intent | Grounded | Refus |")
    print("|---|---:|---:|---:|---:|")
    for langue in sorted({str(d.get("language") or "?") for d in diagnostics}):
        lot = [d for d in diagnostics if str(d.get("language") or "?") == langue]
        reussis = [d for d in lot if not d.get("erreur")]
        nb_refus = sum(1 for d in lot if d.get("attend_refus"))
        nb_sources = len(lot) - nb_refus
        intent = sum(1 for d in reussis if d.get("intent_ok"))
        grounded = sum(
            1
            for d in reussis
            if not d.get("attend_refus") and d.get("grounded") and d.get("sources")
        )
        refus = sum(1 for d in reussis if d.get("attend_refus") and d.get("refus_ok"))
        print(
            f"| {langue} | {len(lot)} | {pct(intent, len(lot))} "
            f"| {pct_ou_tiret(grounded, nb_sources)} | {pct_ou_tiret(refus, nb_refus)} |"
        )


def afficher_confusions(diagnostics: list[dict]) -> None:
    """Matrice de confusion du routeur (route attendue → route prédite)."""
    couples: dict[tuple[str, str], int] = {}
    for diagnostic in diagnostics:
        if diagnostic.get("erreur"):
            continue
        cle = (
            str(diagnostic.get("route_attendue") or "?"),
            str(diagnostic.get("route") or "?"),
        )
        couples[cle] = couples.get(cle, 0) + 1
    if not couples:
        return
    print("\n| Route attendue | Route prédite | Cas |")
    print("|---|---|---:|")
    for (attendue, predite), nombre in sorted(couples.items()):
        marque = "" if attendue == predite else " (erreur)"
        print(f"| {attendue}{marque} | {predite} | {nombre} |")


def main() -> int:
    """Point d'entrée CLI."""
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    racine = Path(sys.argv[1])
    sortie = Path(sys.argv[2])
    resume: dict[str, dict[str, object]] = {}
    inventions: dict[str, tuple[int, int]] = {}
    refus_explicites: dict[str, tuple[int, int]] = {}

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
        grounded = (
            sum(
                1
                for d in reussis
                if not d.get("attend_refus") and d.get("grounded") and d.get("sources")
            )
            / nb_sources
            if nb_sources
            else 0.0
        )
        refus = (
            sum(1 for d in reussis if d.get("attend_refus") and d.get("refus_ok"))
            / nb_refus
            if nb_refus
            else 0.0
        )
        # Le domain recall ne s'applique qu'aux cas qui attendent une source :
        # compter les refus (domaines attendus vides) comme « domaine trouvé »
        # gonflerait artificiellement la métrique.
        domaine = (
            sum(
                1
                for d in reussis
                if not d.get("attend_refus") and d.get("domaine_ok")
            )
            / nb_sources
            if nb_sources
            else 0.0
        )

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
        audites = []
        for d in reussis:
            if not d.get("attend_refus"):
                continue
            valeur = d.get("refus_explicite_ok")
            if valeur is None and d.get("answer"):
                # Bloc produit avant l'ajout du champ : on le recalcule à
                # partir de la réponse archivée, sans changer la définition.
                valeur = est_refus_explicite(d["answer"], d.get("invention_ok"))
            if valeur is not None:
                audites.append({**d, "refus_explicite_ok": valeur})
        refus_explicites[nom] = (
            sum(1 for d in audites if d.get("refus_explicite_ok")),
            len(audites),
        )
        erreurs = total - len(reussis)

        print(
            f"| {nom} | {pct(round(intent * total), total)} "
            f"| {pct_ou_tiret(round(grounded * nb_sources), nb_sources)} "
            f"| {pct_ou_tiret(round(refus * nb_refus), nb_refus)} "
            f"| {pct_ou_tiret(round(domaine * nb_sources), nb_sources)} "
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

    print("\n| Configuration | Chaînes interdites absentes | Couverture | Refus explicite | Couverture refus |")
    print("|---|---:|---:|---:|---:|")
    for nom in PASSES:
        ok, verifies = inventions.get(nom, (0, 0))
        refus_ok, refus_audites = refus_explicites.get(nom, (0, 0))
        print(
            f"| {nom} | {pct_ou_tiret(ok, verifies)} | {verifies} cas "
            f"| {pct_ou_tiret(refus_ok, refus_audites)} | {refus_audites} cas |"
        )
        if nom in resume:
            resume[nom]["invention_ok"] = ok
            resume[nom]["invention_cases"] = verifies
            resume[nom]["refus_explicite_ok"] = refus_ok
            resume[nom]["refus_explicite_cases"] = refus_audites

    baseline = charger_blocs(racine, "baseline")
    if baseline:
        afficher_par_langue(baseline)
        afficher_confusions(baseline)

    sortie.write_text(json.dumps(resume, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nRésumé JSON : {sortie}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
