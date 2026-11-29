# Guide d'apprentissage — comprendre le projet fichier par fichier

Ce guide est pensé pour une personne qui découvre le projet : il explique **pourquoi**
chaque dossier existe, dans quel ordre le lire et quels concepts réviser. La description
exhaustive de chaque fichier est générée dans [`FILE_MANIFEST.md`](FILE_MANIFEST.md)
(`make docs`).

## 1. Parcours de lecture recommandé (90 minutes)

1. `README.md` — vision, acteurs, démarrage.
2. `docs/CONTRACTS.md` — **le contrat entre services** ; tout le reste en découle.
3. `SmartCampus-ClassDiagram.jpg` / `SmartCampus.drawio` — les tables et les 3 acteurs.
4. `services/core-backend/app/db/models.py` — traduction SQL du diagramme.
5. `services/core-backend/app/main.py` — les routes, le middleware, les erreurs.
6. `services/rag-service/app/rag/pipeline.py` — le cœur du RAG ensemble.
7. `services/ai-agent-service/app/graph/workflow.py` — le superviseur LangGraph.
8. `services/data-pipeline/pipeline_runner.py` — document → tables + index.
9. `services/frontend/app/page.tsx` + `styles/globals.css` — l'interface 2i2s.
10. `deploy/kubernetes/` — passage du local au cloud.

## 2. Concepts par dossier

| Dossier | Concepts à apprendre |
|---|---|
| `services/core-backend` | FastAPI, SQLAlchemy async, Alembic, Pydantic, JWT/OTP, Casbin, automaton d'état, RBAC, RGPD, MinIO, ClamAV |
| `services/rag-service` | Embeddings denses, BM25, RRF, cross-encoder, parent-child chunking, CRAG, Self-RAG, Neo4j/Cypher, Qdrant |
| `services/ai-agent-service` | LangGraph StateGraph, nœuds/arêtes conditionnelles, tool calling, mémoire Redis, SSE, WebSocket, Whisper STT/TTS, détection de dialecte |
| `services/data-pipeline` | Crawler poli (robots.txt/sitemap), MIME/magic bytes, SHA-256, pypdf/python-docx/BeautifulSoup, extraction LLM avec preuve, JSONL |
| `services/notification-service` | SMTP asynchrone, templates multilingues, idempotence Redis, retry/backoff |
| `services/frontend` | Next.js App Router, React 19, TypeScript strict, SSR, streaming fetch, cookies httpOnly, design tokens CSS |
| `deploy/nginx` | Reverse proxy, rate limiting, upgrade WebSocket, SSE sans buffering |
| `deploy/kubernetes` | Kustomize, Deployment/Service/Ingress, NetworkPolicy, PVC, HPA, CronJob, probes |
| `tests` | pytest, mocks HTTP, tests de contrat, ablation RAG |

## 3. Comment lire un fichier de service

Chaque fichier Python commence par un **docstring de module** qui explique son rôle,
puis chaque fonction non triviale porte un commentaire sur l'intention (pourquoi), pas
sur la syntaxe (comment). Exemple :

```python
"""Routeur adaptatif : choose la branche RAG selon l'intention de la question."""
def route(query: str) -> Route:
    # Un chiffre exact doit venir de la table, jamais d'une approximations du LLM.
    if looks_like_fee_question(query):
        return Route.STRUCTURED_SQL
```

## 4. Exercices guidés

1. **Ajouter une source** : modifier `SCRAPER_TARGET_DOMAINS`, lancer `make ingest-dry`,
   ouvrir le manifest JSONL et vérifier `sha256` + `mime`.
2. **Voir une archive se créer** : choisir un document contenant un nouveau tarif,
   regarder dans `TraitementDocument` la ligne `created` vs `updated`.
3. **Comparer deux RAG** : appeler `/rag/query?explain=true` avec et sans GraphRAG,
   comparer `branches.graph`.
4. **Tester le RBAC** : avec un token `E`, ouvrir un candidat non affecté : `403 CANDIDATE_003`.
5. **Parler en Derja** : envoyer `kifech ninscri fil IIT ?` et observer
   `language_detected: "tn"`.
6. **Couper le LLM** : arrêter Ollama, vérifier que `/health/ready` passe en 503 et que
   le frontend affiche un état d'erreur clair (pas de réponse inventée).

## 5. Ce qui a volontairement été retiré

- Les **faux vecteurs** hash-based du prototype (`dev` uniquement, derrière un flag).
- Le `VectorStore` en mémoire : remplacé par Qdrant persistant.
- Les tarifs codés en dur (ex. « 6800 DT ») : remplacés par `/internal/formations`.
- Le rôle `A` / « Administrateur » : remplacé par `R` / Responsable.
- Le sélecteur d'acteurs de démonstration du frontend : remplacé par de vrais flux auth.

Le dossier `ml-fine-tuning/` reste comme **matériel optionnel** : la version actuelle
n'entraîne aucun modèle (choix explicite), elle évalue le prompting + le RAG.
