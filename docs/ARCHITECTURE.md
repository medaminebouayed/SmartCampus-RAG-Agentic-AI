# Architecture — SmartCampus AI

## 1. Vue d'ensemble

```
                    ┌──────────────────────────────┐
   Navigateur  ───▶ │ Nginx (80/443, rate-limit,   │
                    │ TLS, SSE, WebSocket)         │
                    └───┬──────────┬──────────┬────┘
                        │          │          │
              ┌─────────▼──┐  ┌────▼──────┐  ┌▼──────────┐
              │ frontend   │  │core-backend│ │ai-agent   │
              │ Next.js    │  │ FastAPI    │  │ LangGraph │
              │ :3000      │  │ :8000      │  │ :8001     │
              └────────────┘  └──┬──┬──┬──┘  └──┬────┬───┘
                                 │  │  │        │    │
                 ┌───────────────┘  │  └────────┘    │
                 ▼                  ▼                ▼
        ┌────────────────┐  ┌──────────────┐  ┌──────────────┐
        │ rag-service    │  │ notification │  │ ingestion    │
        │ :8002          │  │ :8003        │  │ (job)        │
        └──┬──┬──┬───────┘  └──────┬───────┘  └──┬────┬──────┘
           │  │  │                 │             │    │
      ┌────▼──▼──▼─────────────────▼─────────────▼────▼────────┐
      │ Qdrant · Neo4j · PostgreSQL(+pgvector) · Redis · MinIO │
      │ Ollama qwen2.5:7b-instruct · ClamAV (obligatoire)     │
      └─────────────────────────────────────────────────────────┘
```

**Réseau** : `gateway_net` (public), `backend_internal_net` (interne, `internal: true`),
`db_storage_net` (données, `internal: true`) et `egress_net` (sortie Internet sans
port publié, réservée au crawler, au SMTP, au pull Ollama et à l'init des modèles
Hugging Face). Nginx ne voit
**jamais** `/internal/*`. Les appels de service à service exigent l'en-tête
`X-Internal-Token`.

## 2. Responsabilités (un service = une raison de changer)

| Service | Possède | Ne fait jamais |
|---|---|---|
| `core-backend` | SQL métier, auth/JWT/OTP, Casbin, RGPD, MinIO, automaton de statut | Générer du texte LLM, stocker des vecteurs |
| `ai-agent-service` | Graphe LangGraph, détection de dialecte, voix, streaming | Écrire directement dans PostgreSQL, inventer des faits |
| `rag-service` | Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG, SQL facts | Modifier des tables métier, connaître les utilisateurs |
| `notification-service` | Email/OTP/relances, idempotence | Accéder aux tables métier (passage par API interne) |
| `data-pipeline` | Crawl poli, extraction, chunking, structuration avec preuve | Décider quelles lignes SQL écrire (le core le fait) |
| `frontend` | Rendu Next.js, 2i2s design system, états UI | Stocker des secrets ou juger des permissions (le backend tranche) |

## 3. Flux de données critique : document → tables + index

1. **Crawl** (`data-pipeline/crawler/spider.py`) : sitemap + liens, même domaine,
   `robots.txt`, crawl-delay, SSL vérifié, 50 Mo max, **aucun média**.
2. **Extraction** : PDF (pypdf), DOCX (python-docx), HTML (BeautifulSoup) — texte + tableaux.
3. **Nettoyage + chunking** : NFKC, suppression de boilerplate, parent (~1000 car.) /
   enfant (~250 car.) avec préfixe contextuel (établissement + titre).
4. **Structuration** : Ollama `qwen2.5:7b` produit des entités JSON avec `evidence`
   (extrait exact) et `confidence` ; regex déterministe en secours ; seuil 0.65.
5. **Publication double** :
   - `POST /api/v1/internal/structured/upsert` (core-backend) → **UPDATE si `match`
     trouve une ligne, INSERT sinon**. Versions + traitements + audit.
   - `POST /internal/index` (rag-service) → Qdrant (chunks) + Neo4j (graphe).
6. **Cohérence** : le `document_id` (SHA-256) est la clé de rapprochement. Une nouvelle
   version d'un document existant remplace ses chunks (`DELETE` puis `upsert`) et met
   à jour les champs structurés concernés, sans toucher aux autres.

> Pourquoi cette séparation ? Le LLM est spontané : le laisser écrire directement en SQL
> produirait des tarifs fantaisistes. Le `evidence` impose une ancre textuelle, et le
> seuil de confiance refuse les extractions douteuses.

## 4. Décisions d'architecture (ADR abrégées)

| ADR | Décision | Raison |
|---|---|---|
| ADR-01 | 3 acteurs + visiteur (`V/C/E/R`), pas de `A` | Conformité stricte au diagramme de classes fourni |
| ADR-02 | Next.js/React choisi par l'utilisateur malgré la mention Angular du DOCX | Choix explicite ; DTO typés conservés dans `lib/types.ts` |
| ADR-03 | Pas de fine-tuning | Demande utilisateur ; prompt + RAG + évaluation suffisent |
| ADR-04 | Ollama local `qwen2.5:7b-instruct` | Confidentialité + coût + objectif du projet |
| ADR-05 | RAG ensemble adaptatif plutôt qu'un seul pipeline | Chaque architecture apporte une valeur mesurable (`explain=true`) |
| ADR-06 | Écritures SQL uniquement via core-backend | Transactionnalité, audit, RGPD, RBAC centralisés |
| ADR-07 | Qdrant + Neo4j + BM25 persistants | Le prototype en mémoire et les faux vecteurs sont supprimés |
| ADR-08 | Secrets hors du dépôt en production | `.env.example` / `secret.example.yaml` ne contiennent que des placeholders ; `smartcampus-secrets` est créé hors Kustomize et son absence fait échouer `make k8s-apply` |

## 5. Sécurité et conformité

- JWT access 15 min / refresh 7 j avec **rotation** et empreinte en base ; cookies
  `HttpOnly; Secure; SameSite=Strict` ; sessions visiteur glissantes 30 j.
- Casbin + garde de propriété/affectation : `CANDIDATE_003` si un enseignant ouvre un
  dossier non affecté.
- Rate limits Redis : login 5/min, OTP 3/h, chat 30/min, audio 10/min, avec
  `Retry-After` et `X-RateLimit-*`.
- Téléversements : magic bytes (python-magic), ≤50 Mo, scan ClamAV obligatoire
  (`CLAMAV_REQUIRED=true`, 503 si le scanner est indisponible), SHA-256,
  stockage MinIO uniquement.
- RGPD : consentement (IP + horodatage), export JSON, effacement avec rétention
  30 jours pour audit, journal d'accès, chiffrement AES-256 des champs sensibles.
- Réseau : défaut deny-all, DNS autorisé, egress Internet uniquement en HTTPS/SMTP avec exclusion
  du service metadata cloud (`169.254.169.254/32`).

## 6. Observabilité

Tous les services exposent `/health/live` (sans dépendance), `/health/ready` (vrais
tests Postgres/Redis/Qdrant/Neo4j/Ollama/SMTP) et `/metrics` (Prometheus). Les logs JSON
contiennent `request_id`, propagé depuis Nginx (`X-Request-Id`) jusqu'aux réponses.
