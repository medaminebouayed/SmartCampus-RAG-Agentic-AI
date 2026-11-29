# SmartCampus AI — `rag-service` (port interne 8002)

Microservice FastAPI implémentant le **RAG fusionné** (5 phases) décrit dans
`RAG_ARCHITECTURE.md` et les contrats `docs/CONTRACTS.md` (sections 3, 4, 7, 8).
Toute la documentation du code est en français.

> Ce service ne modifie ni `docker-compose.yml`, ni les autres services.
> Il s'insère dans le réseau interne existant : `qdrant:6333`, `neo4j:7687`,
> `ollama:11434`, `core-backend:8000`.
>
> **GPU** : l'image embarque PyTorch CUDA (`torch==2.8.0`) pour `bge-m3` et
> `bge-reranker-v2-m3`. Compose et Kubernetes réservent un GPU NVIDIA
> (`gpus: all` / `nvidia.com/gpu: "1"`). Le NVIDIA Container Toolkit est requis
> sur l'hôte Docker.

---

## 1. Architecture des modules

| Fichier | Rôle |
|---|---|
| `app/core/config.py` | Configuration pydantic-settings (Qdrant, Neo4j, Ollama, core-backend, modèles, jeton interne, `GRAPH_BACKEND`). |
| `app/core/schemas.py` | Contrats Pydantic des corps/réponses et validation stricte des chunks parent-enfant. |
| `app/core/errors.py`, `context.py` | Erreur standardisée `{"error": {...}}` et `request_id` partagé. |
| `app/core/metrics.py`, `middleware.py` | Compteurs Prometheus, histogramme de latence, middleware `X-Request-ID`. |
| `app/rag/embeddings.py` | Embeddings réels `BAAI/bge-m3`, singleton paresseux, vecteurs L2-normalisés. |
| `app/rag/vector_store.py` | Qdrant : collection dimensionnée par le modèle, upsert, recherche filtrée, scroll, suppression. |
| `app/rag/sparse.py` | BM25 Okapi reconstruit depuis les payloads Qdrant, mis en cache avec TTL. |
| `app/rag/rerank.py` | Cross-encoder `BAAI/bge-reranker-v2-m3`, mode dégradé si désactivé. |
| `app/rag/fusion.py` | Reciprocal Rank Fusion (k=60) + hybridation pondérée `alpha`. |
| `app/rag/router.py` | Routage adaptatif : `DIRECT_LLM`, `STRUCTURED_SQL`, `GRAPH_RAG`, `COMPLEX_MULTI_HOP`, `HYBRID_VECTOR_RAG` (français + arabizi). |
| `app/rag/multi_query.py` | Variantes LLM, décomposition comparative, recherche à 2 sauts. |
| `app/rag/crag.py` | Évaluateur CRAG et boucle de raffinement ; refus explicite si aucune preuve. |
| `app/rag/self_rag.py` | Vérification phrase par phrase, suppression/régénération des claims non sourcés. |
| `app/rag/graph_rag.py` | Neo4j (`neo4j://`) avec Cypher paramétré ou repli NetworkX (`embedded`). |
| `app/rag/sql_facts.py` | Faits tarif/durée via `GET core-backend/api/v1/internal/formations` + `X-Internal-Token`. |
| `app/rag/generator.py` | Ollama `/api/generate`, prompts stricts, citations, streaming SSE. |
| `app/rag/pipeline.py` | Orchestration : route → retrieval parallèle → fusion → rerank → parents → CRAG → génération → Self-RAG. |
| `app/main.py` | Endpoints HTTP, handlers d'erreurs, health checks, métriques. |

Les imports lourds (modèles, Qdrant, Neo4j) sont **paresseux** : importer le
service ou lancer les tests ne télécharge aucun modèle et n'ouvre aucune
connexion réseau.

---

## 2. Endpoints

### Indexation — contract §3

```http
POST /internal/index
X-Internal-Token: <INTERNAL_SERVICE_TOKEN>
```
Corps : `document_id`, `source_url`, `etablissement`, `title`, `chunks`
(`chunk_id`, `parent_id`, `content`, `parent_content`, `metadata`) et `graph`
optionnel (`nodes`, `relationships` avec la clé `from`).

Réponse : `{"indexed_chunks": 42, "graph_nodes": 12, "graph_relations": 9,
"qdrant_points": 42}`.

```http
DELETE /internal/index/{document_id}   → {"deleted_chunks": 42}
```

### Requête — contrat §4

```http
POST /rag/query
{"query": "Quelle est la différence entre la prépa IIT et la licence ISB ?",
 "language": "fr", "top_k": 6, "explain": false, "conversation_id": 42}
```

Réponse : `answer`, `sources`, `route`, `grounded`, `reflection`, `branches`,
`latency_ms`. Avec `explain=true`, `branches` contient en plus les extraits de
chaque architecture (dense, BM25, graphe, SQL, variantes multi-requêtes, CRAG).

```http
POST /rag/retrieve   → preuves fusionnées, sans génération
GET  /health/live    → {"status":"UP","service":"rag-service"}
GET  /health/ready   → vérifie réellement Qdrant + Neo4j/NetworkX (503 si DOWN)
GET  /metrics        → exposition Prometheus (requêtes, erreurs, latence)
```

Toutes les erreurs suivent le format §7 :
`{"error":{"code":"RAG_001","message":"...","details":{},"timestamp":"...","request_id":"req_<uuid>"}}`.
Toutes les réponses portent l'en-tête `X-Request-ID`.

---

## 3. Configuration (variables d'environnement)

| Variable | Défaut | Remarque |
|---|---|---|
| `QDRANT_HOST`, `QDRANT_PORT` | `qdrant`, `6333` | Collection `smartcampus_rag`. |
| `QDRANT_COLLECTION_NAME` | `smartcampus_rag` | Créée avec la dimension de `BAAI/bge-m3`. |
| `GRAPH_BACKEND` | `neo4j` | `neo4j` ou `embedded` (NetworkX) ; alias `GRAPH_DB_TYPE` accepté. |
| `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD` | `neo4j://neo4j:7687`, `neo4j`, `…` | Driver natif, Cypher paramétré. |
| `OLLAMA_BASE_URL`, `OLLAMA_MODEL` | `http://ollama:11434`, `qwen2.5:7b-instruct` | Génération, variantes, CRAG, Self-RAG. |
| `EMBEDDING_MODEL_NAME` | `BAAI/bge-m3` | Embeddings denses réels. |
| `RERANKER_MODEL_NAME` | `BAAI/bge-reranker-v2-m3` | Cross-encoder. |
| `RERANKER_ENABLED` | `true` | `false` → reranker passe-plat (mode dégradé). |
| `CORE_BACKEND_URL` | `http://core-backend:8000` | Source déterministe des faits SQL. |
| `INTERNAL_SERVICE_TOKEN` | à remplacer | Protège `/internal/*` avec `X-Internal-Token`. |
| `DEV_FAKE_EMBEDDINGS` | `false` | Bouchon **interdit en production**, avertissement bruyant. |
| `HYBRID_ALPHA`, `RRF_K` | `0.65`, `60` | Pondération dense/BM25 et RRF. |
| `CRAG_*`, `SELF_RAG_ENABLED` | voir `config.py` | Seuils, boucles et vérification. |

Les rôles applicatifs restent ceux du contrat §0 : **Candidat (C),
Enseignant (E), Responsable (R), Visiteur (V)**. Il n'existe aucun rôle
`A`/« Admin » : `R` est le responsable IIT **et** ISB.

---

## 4. Lancer et tester

```bash
# Dans services/rag-service
pip install -r requirements.txt

# Tests unitaires hors ligne (RRF, fusion, routeur, CRAG, validation chunks)
pytest -q tests

# Service local (nécessite les dépendances réseau pour /rag/query)
uvicorn app.main:app --host 0.0.0.0 --port 8002
```

Les tests n'appellent jamais Qdrant, Neo4j, Ollama ou `core-backend` : ils
reposent sur des objets factices et sur les parties déterministes du pipeline.

---

## 5. Hypothèses et limites assumées

1. Le corpus est **exclusivement** celui scrapé officiellement (iit.tn, isb.tn,
   2i2s.tn, nau.tn, isa.tn). Le service n'invente aucune valeur : les tarifs
   et durées viennent de `core-backend`, les passages des chunks indexés.
2. Le chunk parent est déjà fourni dans le payload (`parent_content`) par le
   pipeline d'ingestion ; l'expansion parent ne nécessite donc pas un second
   aller-retour Qdrant.
3. `GRAPH_BACKEND=neo4j` suppose Neo4j joignable sur `neo4j://` ; avec
   `embedded`, le graphe est en mémoire et reconstruit à chaque indexation
   (adapté aux tests/démonstrations, non persistant).
4. Le reranker et les embeddings sont chargés au premier appel (démarrage
   rapide du conteneur) ; `DEV_FAKE_EMBEDDINGS` est refusé si `APP_ENV=production`.
5. `/rag/query` est protégé par le réseau interne et proxifié par
   `core-backend` selon la table des routes ; seules les routes `/internal/*`
   exigent en plus `X-Internal-Token`.
6. En cas d'absence de preuve, CRAG renvoie explicitement
   « information officielle introuvable dans le corpus officiel disponible. »
   et `grounded=false`, sans aucune affirmation inventée.
