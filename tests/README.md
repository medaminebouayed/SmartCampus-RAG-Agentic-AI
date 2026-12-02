# Tests — SmartCampus AI

Deux niveaux de tests :

1. **`tests/contract/`** — tests statiques sans dépendance externe : cohérence de
   `docs/CONTRACTS.md`, topologie Docker/Kustomize, absence du rôle `A`.
   Exécution : `python -m pytest -q tests/contract`.
2. **`services/<service>/tests/`** — tests unitaires de chaque microservice avec
   mocks HTTP (aucune base, aucun LLM nécessaire). Exécution : `make test`.
   Pour `core-backend`, préfixer avec `$env:TESTING='true'` (PowerShell) ou
   `TESTING=true` (bash) afin de désactiver le contrôle des secrets de production.

Le benchmark RAG est dans `tests/evaluation/golden_questions.jsonl` et est lancé par
`python scripts/evaluate_rag.py --base-url http://localhost:8002 --workers 1`
(voir [`docs/EVALUATION.md`](../docs/EVALUATION.md)). Le mode `explain` est déjà
envoyé par le script pour chaque cas. Sur un GPU de 8 Go, garder `--workers 1` :
plusieurs requêtes simultanées saturent la VRAM partagée entre Ollama, bge-m3 et
le reranker.
