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
| Voir les sources réellement ingérées | `cat docs/DATA_SOURCES.md` |
| Créer le Responsable initial | `make seed` |
| Envoyer les relances | `POST http://localhost:8003/internal/reminders/run` + token interne |
| Voir l'état des agents | `GET /api/v1/admin/agents/status` (rôle R) |
| Exporter un dossier candidat | `GET /api/v1/candidates/me/export` (rôle C) |
| Sauvegarder | voir `docs/DEPLOYMENT.md` §2 |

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
