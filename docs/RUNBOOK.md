# Runbook — exploitation et démonstration

## 1. Démarrage complet (20 min)

```bash
make build            # 3-6 min (première fois)
make up               # 1 min
make ollama-pull      # 3-10 min selon le réseau (qwen2.5:7b-instruct)
make ingest           # 5-15 min (5 domaines, crawl poli)
make health           # tous les /health/ready doivent répondre UP
```

Vérification GPU (obligatoire, pas de repli CPU en production) :

```bash
docker run --rm --gpus all smartcampus-rag-service \
  python -c "import torch; print(torch.__version__, torch.version.cuda, torch.cuda.is_available())"
# attendu : 2.8.0 (+cu128), True
docker compose exec rag-service nvidia-smi --query-gpu=name,memory.used --format=csv
```

Vérification rapide :

```bash
curl -s localhost:8002/rag/query -H 'Content-Type: application/json' \
  -d '{"query":"Quelles formations à l'IIT ?","language":"fr","explain":true}'
```

La réponse doit contenir `sources[]` non vide et `branches` avec `vector`, `bm25`,
`graph`, `sql`, `fused_top`.

## 2. Opérations courantes

| Action | Commande |
|---|---|
| Réindexer après un nouveau document | `POST /api/v1/documents/{id}/reindex` (rôle R) |
| Forcer l'ingestion complète | `make ingest` |
| Ingestion sans écriture (dry-run) | `make ingest-dry` |
| Reprendre après incident sans recrawler | `SKIP_CRAWL=true docker compose up -d ingestion-worker` |
| Voir les sources réellement ingérées | `cat docs/DATA_SOURCES.md` |
| Créer le Responsable initial | `make seed` |
| Envoyer les relances | `POST http://localhost:8003/internal/reminders/run` + token interne |
| Voir l'état des agents | `GET /api/v1/admin/agents/status` (rôle R) |
| Exporter un dossier candidat | `GET /api/v1/candidates/me/export` (rôle C) |
| Sauvegarder | voir `docs/DEPLOYMENT.md` §2 |

## 2 bis. Incident : lenteur extrême ou `exit 137` sur `ollama` / `rag-service`

Symptôme observé pendant le benchmark : latences de 40–90 s, puis
`smartcampus-ollama` et `smartcampus-rag` en `Exited (137)` sans `OOMKilled`
cgroup (pression mémoire côté hôte).

1. `nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader`
   → sur 8 Go, `qwen2.5:7b` + bge-m3 + bge-reranker ne tiennent pas ensemble.
2. Vérifier que `docker-compose.yml` conserve :
   `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_CONTEXT_LENGTH=4096`,
   `OLLAMA_MAX_LOADED_MODELS=1` et `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True`.
3. Relancer **un seul** benchmark à `--workers 1` ; ne pas relancer `--workers 2+`
   sur un GPU de 8 Go.
4. Si les conteneurs sont tombés : `docker compose up -d --no-build` puis attendre
   `/health/ready`, avant de reprendre le bloc courant (`--offset`/`--limit`).

## 3. Incident : réponse sans source

1. `curl localhost:8002/health/ready` → si 503, Qdrant/Neo4j indisponibles.
2. `docs/DATA_SOURCES.md` → si vide, le corpus n'a pas été ingéré (`make ingest`).
3. Vérifier le mode `explain=true` : si `branches.sql.rows = 0` et `vector.docs = 0`,
   la question n'a pas de support officiel → le refus est **le comportement attendu**.
4. Ne jamais « corriger » en ajoutant une valeur codée en dur.

## 4. Incident : documentscraped mais tables inchangées

1. Ouvrir le rapport `/api/v1/internal/structured/upsert` (`skipped_low_confidence`).
2. Vérifier l'extrait `evidence` : le champ doit apparaître **littéralement** dans le document.
3. Si confiance < 0.65, réécrire le prompt de structuration ou ajouter un regex
   déterministe dans `data-pipeline/structurer/` — ne pas baisser le seuil en production.
4. Vérifier `VersionDocument` / `TraitementDocument` pour l'audit de la modification.
5. Les contrats déjà structurés sont persistés dans `/app/data/processed/payloads/`
   et les identifiants publiés dans `/app/data/processed/published_documents.json`
   du volume `smartcampus_scraped_data` : une panne réseau ou un redémarrage ne
   rejoue pas la structuration Ollama des documents déjà traités (voir la commande
   de reprise ci-dessus). Le dossier hôte `data/processed/` n'est pas le journal
   actif du conteneur.
6. Si le journal semble régresser pendant une reprise, vérifier qu'aucun conteneur
   one-off n'écrit encore dans le même volume :
   `docker ps -a --filter name=smartcampus-ingestion` ne doit afficher que
   `smartcampus-ingestion`. Supprimer tout `smartcampus-ingestion-worker-run-*`
   résiduel avant de relancer.
7. `documents_seen` compte les enregistrements du manifeste, pas les identifiants
   uniques. Comparer `published_documents.json` au nombre de `document_id`
   distincts du manifeste avant de conclure à une perte : les doublons et les
   documents au texte trop court sont volontairement ignorés.
8. Le conteneur peut terminer avec le code `1` alors que `publish_failures = 0` :
   `pipeline_runner.py` compte aussi les erreurs sources non fatales du crawl
   (`crawl_errors`). Le résumé JSON fait foi ; aucune citation n'est produite
   pour ces sources indisponibles.

## 5. Incident : 403 sur un candidat

- Code `CANDIDATE_003` : l'enseignant n'est pas affecté.
- Le Responsable doit valider l'affectation :
  `POST /candidates/{id}/auto-assign` puis `PATCH /candidates/{id}/assign`.
- Vérifier le statut du dossier : l'auto-assign n'est autorisé qu'à partir de `QCM_FAIT`.

## 6. Démo de soutenance (20 min, fidèle à l'énoncé)

| Minute | Démonstration |
|---|---|
| 0–2 | Afficher l'architecture et les 3 acteurs + visiteur (diagramme) |
| 2–5 | Chat en français avec citation source (clic sur l'URL) |
| 5–7 | Bascule Derja / Arabizi, puis vocal (Whisper) |
| 7–10 | Question sur un tarif : montrer que la valeur vient de la table (`SQL facts`) |
| 10–12 | Question passerelle : montrer le nœud graphe Neo4j dans `explain=true` |
| 12–14 | Montrer un document officiel modifié → mise à jour de la table + version |
| 14–16 | Parcours : profil → recommandation justifiée → préinscription (OTP) → QCM |
| 16–18 | Affectation + RDV + notification de rappel |
| 18–20 | Tableau d'évaluation (ablation RAG) et RGPD (export / effacement) |

## 7. Commandes de diagnostic utiles

```bash
docker compose logs -f rag-service
docker compose exec postgres psql -U $POSTGRES_USER -d $POSTGRES_DB -c '\dt'
docker compose exec qdrant wget -qO- localhost:6333/collections
kubectl -n smartcampus describe cronjob smartcampus-ingestion-cronjob
kubectl -n smartcampus get networkpolicy
```
