# Déploiement — SmartCampus AI

## 1. Prérequis

- Docker ≥ 27 et Compose v2 (validation faite avec Docker 29.5.2).
- 12 Go de RAM minimum (Ollama 7B + bge-m3 + reranker + Neo4j + PostgreSQL).
- **GPU NVIDIA + NVIDIA Container Toolkit** : `rag-service` (`bge-m3` +
  `bge-reranker-v2-m3`), Ollama (`qwen2.5:7b-instruct`) et `ai-agent-service`
  (`faster-whisper`) sont construits/lancés sur CUDA (`gpus: all` dans Compose,
  `EMBEDDING_DEVICE=cuda`, `RERANKER_DEVICE=cuda`, `WHISPER_DEVICE=cuda`,
  `WHISPER_COMPUTE_TYPE=float16`). PyTorch est épinglé en build CUDA
  (`torch==2.8.0`, jamais le suffixe `+cpu`). Vérifier l'hôte avec
  `docker run --rm --gpus all nvidia/cuda:13.2.2-base-ubuntu24.04 nvidia-smi`.
  **VRAM** : 8 Go suffisent pour démarrer, mais `qwen2.5:7b`, bge-m3 et le
  reranker ne cohabitent pas entièrement ; Ollama est donc borné à
  `OLLAMA_NUM_PARALLEL=1` et les benchmarks tournent à `--workers 1`. Pour des
  latences p95 < 8 s, prévoir **16 Go de VRAM ou plus** (ou un GPU dédié par
  famille de modèles).
- Kubernetes ≥ 1.29 + `kubectl` + NVIDIA GPU Operator (device plugin) + contrôleur
  Ingress nginx + cert-manager (optionnel) pour le cluster. Les manifests RAG,
  Ollama et agent demandent `nvidia.com/gpu: "1"`.
- **Cluster mono-GPU** : Ollama et `rag-service` demandent chacun un GPU entier ;
  sur un nœud à un seul GPU, ils ne seront pas planifiés ensemble. Utiliser soit
  un nœud à ≥ 2 GPU, soit le time-slicing NVIDIA (partage du device), soit
  `docker compose` pour la démonstration mono-GPU. Ce point est une limite
  d'infrastructure, pas un fallback CPU.
- Node 22 pour le développement frontend, Python 3.12 pour les tests hors conteneur.

## 2. Docker Compose

```bash
cp .env.example .env
# Remplacer SECRET_KEY, INTERNAL_SERVICE_TOKEN, mots de passe, SMTP
make build && make up
# rag-model-init (one-shot) télécharge bge-m3 + bge-reranker dans hf_cache
# avant que rag-service n'accepte ses premières requêtes.
make ollama-pull
make ingest
make health
```

`docker-compose.override.yml` est chargé automatiquement en développement et expose
les ports 3000, 8000–8003, 5432, 6379, 9000/9001, 6333, 7474/7687, 11434.
**En production** : `docker compose -f docker-compose.yml up -d` (sans override).

> **MinIO (migration 2025)** : l'édition Community n'est plus distribuée en image
> sur Docker Hub (`minio/minio` a été retiré, distribution source-only). Compose et
> Kustomize utilisent `cgr.dev/chainguard/minio@sha256:304e0bbe…` : build AGPLv3
> maintenu, sans licence propriétaire, multi-arch (amd64/arm64) et épinglé par digest.
> Le healthcheck Compose utilise `mc ready local` via `MC_HOST_local`, construit depuis
> `.env` ; si `MINIO_ROOT_PASSWORD` contient des caractères réservés (`@ : / # …`),
> les encoder en URL.
>
> Ollama est également épinglé par digest (v0.40.17) : le tag `0.11.10` n'était plus
> téléchargeable de façon fiable. L'API reste compatible et le modèle est conservé
> dans le volume `ollama_data`.

Réseau :
- `gateway_net` : Nginx + frontend + core + agent (routes publiques).
- `backend_internal_net` (`internal: true`) : appels de service, token interne.
- `db_storage_net` (`internal: true`) : données.
- `egress_net` : sortie Internet contrôlée, **sans port publié**, uniquement pour
  le crawler (5 sites officiels), l'envoi SMTP des OTP, le pull du modèle Ollama
  et le téléchargement initial des modèles Hugging Face (`rag-model-init`,
  `whisper-model-init`) ainsi que les signatures ClamAV (`freshclam`).
  Les deux réseaux internes restent `internal: true` : aucun service applicatif
  n'est exposé directement via cette sortie.

Les services one-shot `rag-model-init` et `whisper-model-init` échouent
explicitement si Hugging Face est injoignable : aucun embedding ni aucune
transcription simulée n'est utilisé en production. `clamav` est obligatoire
(`CLAMAV_REQUIRED=true`) et `core-backend` ne démarre qu'une fois le scanner
déclaré healthy.

Sauvegardes :

```bash
docker compose exec postgres pg_dump -U $POSTGRES_USER $POSTGRES_DB > backup.sql
docker compose exec neo4j neo4j-admin database dump neo4j --to-path=/backups
docker run --rm -v smartcampus_minio_data:/data -v $PWD:/backup alpine tar czf /backup/minio.tgz -C /data .
```

Restitution : arrêter les services applicatifs, restaurer les volumes, redémarrer,
puis `make ingest` pour resynchroniser Qdrant/Neo4j depuis les documents.

## 3. Kubernetes (Kustomize)

```bash
# Le Secret n'est PAS versions dans Kustomize. Créez d'abord un fichier
# .env.production réel (aucune valeur « replace-me » / « change-me »).
# MODELE : deploy/kubernetes/secret.example.yaml
kubectl create namespace smartcampus --dry-run=client -o yaml | kubectl apply -f -
kubectl -n smartcampus create secret generic smartcampus-secrets --from-env-file=.env.production
kubectl create secret tls smartcampus-tls --cert=cert.pem --key=key.pem -n smartcampus
make k8s-apply
kubectl -n smartcampus get pods
kubectl -n smartcampus logs -f deploy/rag-deployment
```

Ce qui est déployé : namespace, ConfigMap, **réseau deny-all**,
5 PVC (dont Ollama), 6 services infrastructure, 6 services applicatifs, CronJob
d'ingestion nocturne (02:00), Ingress TLS pour `smartcampus.iit.tn` et
`smartcampus.isb.tn`, 3 HPA (core, agent, rag).

Le secret `smartcampus-tls` doit exister avant l'apply (sinon l'Ingress reste en
attente). En environnement de démonstration, retirer le bloc `spec.tls` de
`deploy/kubernetes/ingress.yaml`.

Mise à jour : `kubectl -n smartcampus set image deploy/core-backend-deployment
core-backend=registry/smartcampus-core:vX.Y.Z` (les images `latest` sont à remplacer
par des tags immuables en production).

## 4. Secrets — règle d'or

| Variable | Où la définir |
|---|---|
| `SECRET_KEY`, `ENCRYPTION_KEY`, `INTERNAL_SERVICE_TOKEN`, `FIRST_RESPONSABLE_PASSWORD` | Coffre (Vault / SOPS / Secret manager) |
| `POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `MINIO_ROOT_PASSWORD`, `NEO4J_PASSWORD` | Coffre |
| `SMTP_PASSWORD` | Coffre |
| URLs, noms de modèles, timeouts | ConfigMap (non secrets) |

`deploy/kubernetes/secret.example.yaml` ne contient **que des espaces réservés**
et n'est **pas appliqué** par Kustomize. Le Secret réel est créé hors du dépôt
avec `kubectl create secret ... --from-env-file=.env.production`, puis validé par
le `make k8s-apply` (échec explicite s'il manque). Le core-backend refuse aussi
de démarrer en production si `SECRET_KEY`, `ENCRYPTION_KEY`,
`INTERNAL_SERVICE_TOKEN` ou `FIRST_RESPONSABLE_PASSWORD` gardent une valeur
de développement.

## 5. Health, metrics, logs

```bash
curl -s localhost/health/gateway
curl -s localhost:8000/health/ready   # Postgres + Redis
curl -s localhost:8001/health/ready   # core + rag + Ollama (/api/tags)
curl -s localhost:8002/health/ready   # Qdrant + Neo4j
curl -s localhost:8003/health/ready   # Redis (+ SMTP seulement si SMTP_PROBE_ON_READY=true)
curl -s localhost:8000/metrics
```

`SMTP_PROBE_ON_READY=false` (défaut retenu dans `.env`) évite qu'une panne du
fournisseur SMTP externe marque le service de notifications `unhealthy` : la
disponibilité du service ne dépend pas d'un tiers hors du cluster.

Les logs JSON incluent `request_id` ; le corréler entre Nginx, core, agent, RAG et
notifications dans le SIEM.

## 6. Scaling et performance

- HPA core 2→8 (CPU 75 %, RAM 80 %), agent 2→6 (CPU 80 %), rag 2→6 (CPU 75 %).
- Ollama et les bases restent à 1 replica (état / GPU). Pour monter en charge,
  déployer Ollama en StatefulSet avec plusieurs réplicas derrière un load balancer
  et un modèle partagé sur PVC ReadWriteMany.
- Modèles HF mis en cache (`hf_cache` / `emptyDir` K8s) : premier démarrage lent,
  redémarrages rapides.
- Crawler : exécution nocturne, `concurrency=5`, délai poli par domaine.

## 7. Incidents fréquents

| Symptôme | Cause probable | Action |
|---|---|---|
| `/health/ready` rag = 503 | Qdrant ou Neo4j non prêt | `docker compose logs qdrant neo4j` ; attendre |
| Réponses sans sources | Corpus vide | `make ingest` puis vérifier `docs/DATA_SOURCES.md` |
| 504 LLM | Ollama en surcharge | `make ollama-pull`, augmenter `OLLAMA_MAX_TOKENS` ou limiter la concurrence |
| 429 | Rate limit | Respecter `Retry-After` |
| 403 CANDIDATE_003 | Enseignant non affecté | `PATCH /candidates/{id}/assign` par le Responsable |
| Documents non mis à jour | Confiance < 0.65 | Voir `TraitementDocument` et l'extrait `evidence` |
