#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Test de fumée de bout en bout : vérifie les services et le contrat RAG.

Le script ne dépend que de la bibliothèque standard, donc il peut être lancé
depuis la machine hôte ou depuis un conteneur minimal.

Usage : python scripts/smoke.py --host http://localhost
"""

from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.request
from typing import Any

SERVICES = [
    ("gateway", 80, "/health/gateway"),
    ("frontend", 3000, "/"),
    ("core-backend", 8000, "/health/live"),
    ("ai-agent", 8001, "/health/live"),
    ("rag-service", 8002, "/health/live"),
    ("notification", 8003, "/health/live"),
]


def get(url: str, timeout: int = 10) -> tuple[int, str]:
    """Effectue un GET et retourne (code HTTP, corps)."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as reponse:
            return reponse.status, reponse.read().decode("utf-8", errors="replace")[:200]
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", errors="replace")[:200]
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return 0, str(exc)


def post_json(url: str, corps: dict[str, Any], timeout: int = 180) -> tuple[int, dict]:
    """Effectue un POST JSON et retourne (code HTTP, corps décodé)."""
    requete = urllib.request.Request(
        url,
        data=json.dumps(corps).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(requete, timeout=timeout) as reponse:
            return reponse.status, json.loads(reponse.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, {}
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return 0, {"error": str(exc)}


def main() -> int:
    """Point d'entrée CLI."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="http://localhost")
    parser.add_argument("--query", default="Quelles formations propose l'IIT ?")
    args = parser.parse_args()

    echecs = 0
    print("| Service | Code | Résultat |")
    print("|---|---:|---|")
    for nom, port, chemin in SERVICES:
        url = args.host.rstrip("/") + (chemin if port == 80 else f":{port}{chemin}")
        code, corps = get(url)
        ok = code == 200
        echecs += 0 if ok else 1
        print(f"| {nom} | {code} | {'OK' if ok else corps[:80]} |")

    url_rag = args.host.rstrip("/") + ":8002/rag/query"
    code, rep = post_json(url_rag, {"query": args.query, "language": "fr", "explain": True})
    champs = ("answer", "sources", "route", "grounded", "reflection", "branches", "latency_ms")
    manquants = [c for c in champs if c not in rep]
    ok = code == 200 and not manquants
    echecs += 0 if ok else 1
    print(f"| rag/query | {code} | {'OK' if ok else f'champs manquants: {manquants} {rep}'} |")
    if code == 200:
        print(f"\nRoute: {rep.get('route')} | sources: {len(rep.get('sources', []))} "
              f"| grounded: {rep.get('grounded')} | {rep.get('latency_ms')} ms")
        print(f"Réponse (extrait) : {str(rep.get('answer', ''))[:300]}")
    print("\nRÉSULTAT :", "TOUT EST OK" if echecs == 0 else f"{echecs} échec(s)")
    return 0 if echecs == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
