# SmartCampus AI — Plateforme d'orientation universitaire (IIT · ISB · 2I2S)

> Agent conversationnel multilingue (français, tunisien Derja, Arabizi) qui accompagne
> un visiteur depuis la première question jusqu'à l'entretien d'admission. Le contrat
> du RAG est de répondre **uniquement** à partir de documents officiels ingérés et
> indexés, avec citation de la source (URL + page) ; aucune donnée d'admission n'est
> inventée.
>
> **État vérifié le 2026-12-02** : le corpus officiel est ingéré et indexé
> (PostgreSQL 1 116 documents, Qdrant 18 687 points, Neo4j 125 formations —
> détail et limites dans [`docs/EVALUATION_RESULTS.md`](docs/EVALUATION_RESULTS.md)).
> Le benchmark RAG complet et ses ablations sont suivis dans le même document ;
> les chiffres ne sont publiés qu'après exécution réelle, jamais extrapolés.

## 1. Ce que le système fait

| Étape du parcours | Ce qui se passe |
|---|---|
| 1. Découverte | Le visiteur chatte en texte ou à la voix ; la langue est détectée automatiquement (fr / tn / arabizi, avec code-switching). |
| 2. Profil | Le graphe agent extrait le niveau, les matières, les contraintes et les objectifs dans une mémoire long terme. |
| 3. Orientation | Le RAG renvoie des formations avec **justification sourcée** (prérequis, passerelles, débouchés, tarifs officiels). |
| 4. Préinscription | Après OTP + consentement RGPD, le dossier est créé et passe par un automaton d'états strict. |
| 5. QCM adaptatif | Des questions ciblées sont générées ; les bonnes réponses sont masquées au candidat. |
| 6. Entretien | Affectation hybride (proposition LangGraph + validation du Responsable), créneaux, rappels. |
| 7. Décision | Le résultat d'entretien est saisi par l'enseignant ; si « admis », le visiteur est converti en candidat de façon atomique. |

### Acteurs — **3 acteurs + visiteur**, conformément au diagramme de classes

```
Visiteur (V) ──OTP/admis──> Candidat (C)
                                │
                    Enseignant (E)  ← affectation explicite (CANDIDATE_003 sinon)
                                │
                         Responsable (R)  ← périmètre global IIT + ISB
```

⚠️ **Il n'y a pas de rôle « Administrateur » distinct.** Le `Responsable` (`R`) absorbe
l'administrateur unifié et la Direction du DOCX. Dans le code, aucun `RoleEnum.A`, aucun
policy Casbin `A`, aucun libellé UI « Admin ».

### RAG — assemblage de architectures, pas un pipeline unique

`Adaptive Hybrid Ensemble + Verify` : routage par intention → dense (bge-m3) + sparse BM25
+ multi-query RRF → cross-encoder → expansion parent-child → **CRAG** (rejet des contextes
hors-sujet) → génération Qwen 2.5 → **Self-RAG** (vérification phrase par phrase) →
citations. `GraphRAG` (Neo4j) traite les relations/prérequis ; `Text-to-SQL` traite les
chiffres exacts ; `?explain=true` expose la contribution de chaque branche.

### Effet des documents sur la base relationnelle

Le pipeline d'ingestion ne se contente pas de remplir Qdrant : il **extrait des entités
structurées** (formation, tarif, spécialité, programme, matière, équivalence, FAQ) avec
un extrait de preuve (`evidence`) et un score de confiance, puis le core-backend fait un
**upsert** : mise à jour de la ligne existante **ou création** si l'information est nouvelle.
Chaque écriture produit une `VersionDocument` + un `TraitementDocument` (traçabilité).

## 2. Démarrage rapide

```bash
cp .env.example .env          # puis remplacer TOUS les secrets
make build
make up
make ollama-pull              # télécharge qwen2.5:7b-instruct (une seule fois)
make ingest                   # crawl réel des 5 sites + structuration + indexation
```

> **GPU obligatoire** : `rag-service` (bge-m3 + reranker), Ollama (Qwen 2.5) et
> `ai-agent-service` (Whisper) sont exécutés sur CUDA (`gpus: all` dans Compose,
> `nvidia.com/gpu: "1"` en Kubernetes). PyTorch est installé en variant CUDA officiel
> (`torch==2.8.0`, jamais `+cpu`). Voir `docs/DEPLOYMENT.md` pour le NVIDIA Container
> Toolkit et la vérification `nvidia-smi`.

- Interface : <http://localhost/> (Nginx) ou <http://localhost:3000/> (Next.js direct)
- Documentation OpenAPI : <http://localhost/docs> (schéma : <http://localhost/openapi.json>)
- État : `make health` (vrais `/health/ready`, pas des constantes)

> La passerelle Nginx ne publie que les routes métier `/api/v1/*`, `/ws/chat`,
> `/health/*`, `/docs` et `/openapi.json`. Elle refuse explicitement (HTTP 403)
> `/internal/*`, `/api/internal/*` et `/api/v1/internal/*` ; ces routes restent
> en outre protégées par l'en-tête `X-Internal-Token` et par le réseau interne.

Pour un pipeline sans écriture en base : `make ingest-dry` (sortie JSONL dans `scraped_data`).

L'ingestion est **reproductible et reprenable** : chaque document est structuré une
seule fois, puis ses deux contrats sont persistés dans `scraped_data/processed/payloads/`
avant publication. Après un incident, relancer
`SKIP_CRAWL=true docker compose up -d ingestion-worker` reprend exactement là où le
job s'est arrêté, sans recrawler ni rejouer Ollama. La publication parallélise la
structuration (`OLLAMA_NUM_PARALLEL=5`) mais sérialise les upserts SQL pour préserver
l'atomicité.

> Le point d'entrée officiel NAU est `https://nau.tn` : `www.nau.tn` présente un
> certificat avec hostname mismatch. Le crawler utilise donc l'apex canonique et
> **ne désactive jamais la vérification TLS**. Les domaines `nau.tn` et `www.nau.tn`
> restent tous deux acceptés comme sources du même établissement.

## 3. Structure du dépôt

```
services/
  frontend/            Next.js 15 · React 19 · TypeScript · design 2i2s
  core-backend/        FastAPI · Casbin · PostgreSQL · MinIO · RGPD (source de vérité métier)
  ai-agent-service/    FastAPI · LangGraph · dialectes · Whisper · SSE/WebSocket
  rag-service/         FastAPI · Qdrant · BM25 · reranker · CRAG · Self-RAG · Neo4j
  notification-service/FastAPI · SMTP · OTP · relances · idempotence Redis
  data-pipeline/       crawler poli · extracteurs · chunking · structuration LLM · publisher
deploy/
  nginx/               passerelle publique (rate limit, SSE, WebSocket)
  kubernetes/          Kustomize : 6 services + 6 infra + CronJob d'ingestion + netpol
docs/                  documentation complète (voir ci-dessous)
ml-fine-tuning/        pipeline optionnel / futur — NON utilisé dans cette version
scripts/               génération de documentation et utilitaires
tests/                 tests de contrat et de fumée inter-services
```

## 4. Documentation

| Document | Contenu |
|---|---|
| [`docs/CONTRACTS.md`](docs/CONTRACTS.md) | **Source de vérité** des formats inter-services |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | services, flux de données, décisions d'architecture |
| [`docs/RAG_ARCHITECTURE.md`](docs/RAG_ARCHITECTURE.md) | chaque architecture RAG, la fusion et pourquoi |
| [`docs/API.md`](docs/API.md) | catalogue complet des routes, DTO, RBAC, erreurs |
| [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) | Docker, Kubernetes, TLS, sauvegardes, secrets |
| [`docs/DATA_SOURCES.md`](docs/DATA_SOURCES.md) | État du corpus et domaines officiels autorisés (généré après ingestion) |
| [`docs/EVALUATION.md`](docs/EVALUATION.md) | protocole et métriques du benchmark RAG/dialectes |
| [`docs/EVALUATION_RESULTS.md`](docs/EVALUATION_RESULTS.md) | résultats mesurés, environnement GPU et ablations |
| [`docs/LEARNING_GUIDE.md`](docs/LEARNING_GUIDE.md) | guide d'apprentissage fichier par fichier |
| [`docs/FILE_MANIFEST.md`](docs/FILE_MANIFEST.md) | description de **chaque fichier** (généré) |
| [`docs/RUNBOOK.md`](docs/RUNBOOK.md) | exploitation, incident, démo 20 minutes |

## 5. Vérification

```bash
make test       # pytest des 5 services (sans dépendances externes)
make verify     # tests + build + démarrage + health
```

La CI GitHub Actions (`.github/workflows/ci.yml`) exécute quatre jobs :

1. `static` : validation YAML des 25 manifests et tests de contrat
   (`python -m pytest tests/contract`).
2. `services` : tests unitaires des cinq services Python avec `TESTING=true`
   (aucune base ni GPU requis).
3. `frontend` : `npm ci` + `next build`.
4. `docker` : `docker compose config` puis build des images sans CUDA
   (`core-backend`, `ai-agent`, `notification`, `ingestion`, `frontend`) ; les
   images CUDA ne sont pas construites sur un runner sans GPU.

Les tests d'inférence utilisent Ollama `qwen2.5:7b-instruct` en local. **Aucun
fine-tuning** n'est réalisé : le dossier `ml-fine-tuning/` est conservé comme matériel
optionnel et explicitement documenté comme tel.
