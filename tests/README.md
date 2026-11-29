# Tests — SmartCampus AI

Deux niveaux de tests :

1. **`tests/contract/`** — tests statiques sans dépendance externe : cohérence de
   `docs/CONTRACTS.md`, topologie Docker/Kustomize, absence du rôle `A`.
   Exécution : `python -m pytest -q tests/contract`.
2. **`services/<service>/tests/`** — tests unitaires de chaque microservice avec
   mocks HTTP (aucune base, aucun LLM nécessaire). Exécution : `make test`.

Le benchmark RAG est dans `tests/evaluation/golden_questions.jsonl` et est lancé par
`python scripts/evaluate_rag.py --base-url http://localhost:8002 --explain`
(voir [`docs/EVALUATION.md`](../docs/EVALUATION.md)).
