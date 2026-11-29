# Guide de Déploiement Production & Cloud-Native — SmartCampus AI

Ce document détaille l'ensemble des procédures d'installation, de configuration réseau, de supervision et de mise en production de la plateforme **SmartCampus AI** pour les environnements **Docker Compose** et **Kubernetes**.

---

## 1. Prérequis Système

| Composant | Environnement Minimum | Environnement Recommandé (Production) |
| :--- | :--- | :--- |
| **Système d'Exploitation** | Linux (Ubuntu 22.04+), Windows WSL2, macOS | Linux (Ubuntu Server / Debian / RHEL) |
| **CPU** | 4 cœurs | 8 à 16 cœurs vCPU |
| **Mémoire RAM** | 8 Go | 16 à 32 Go |
| **Disque / Stockage** | 50 Go SSD | 200 Go+ NVMe SSD |
| **Outils Requis** | Docker 24+, Docker Compose v2.20+, Python 3.11+, kubectl, kustomize | Docker, Kubernetes 1.28+, Ingress-NGINX, Cert-Manager |

---

## 2. Configuration Centralisée (.env)

Toutes les variables de configuration sont centralisées à la racine du projet dans le fichier `.env`.

### Variables Clés de Production :
```bash
# Mode
APP_ENV=production
DEBUG=false
LOG_LEVEL=INFO

# Clé secrète JWT (générer via: openssl rand -hex 32)
SECRET_KEY=votre_cle_secrete_ultra_robuste_production_2026

# Base de Données PostgreSQL
POSTGRES_SERVER=postgres
POSTGRES_PORT=5432
POSTGRES_DB=smartcampus_db
POSTGRES_USER=smartcampus_user
POSTGRES_PASSWORD=smartcampus_secure_password_2026

# Moteur de Graphe (Neo4j ou Embedded)
GRAPH_DB_TYPE=neo4j
NEO4J_URI=bolt://neo4j:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=smartcampus_neo4j_2026

# Modèle Ollama
OLLAMA_BASE_URL=http://ollama:11434
OLLAMA_MODEL=qwen2.5:7b-instruct

# Cookies d'authentification
COOKIE_SECURE=false          # valeur locale HTTP uniquement
COOKIE_SAMESITE=strict
```

> Les cookies `access_token`, `refresh_token` et `visitor_session` sont toujours
> `HttpOnly` ; leurs attributs `Secure`, `SameSite` et `Domain` sont pilotés par
> `COOKIE_SECURE`, `COOKIE_SAMESITE` et `COOKIE_DOMAIN`. Le `.env` local utilise
> `COOKIE_SECURE=false` car la passerelle est en HTTP sur `localhost`. **En
> production, la terminaison TLS doit être configurée (Ingress / Nginx) et
> `COOKIE_SECURE=true` est obligatoire** : avec `false`, les cookies seraient
> transmis en clair.

---

## 3. Déploiement avec Docker Compose (Zero-Trust Network)

### Architecture Réseau Privé :
Le fichier `docker-compose.yml` met en place 4 sous-réseaux :
1.  **`gateway_net`** : Sous-réseau d'entrée public où seul le conteneur NGINX Gateway expose les ports 80 et 443 (le frontend et les API y sont présents sans port publié).
2.  **`backend_internal_net`** : Sous-réseau privé (`internal: true`) pour les appels de service à service entre core-backend, ai-agent-service, rag-service, notification-service et le worker d'ingestion.
3.  **`db_storage_net`** : Sous-réseau privé **interne étanche** (`internal: true`) sans accès public. Il héberge PostgreSQL, Redis, MinIO, Qdrant, ClamAV, Neo4j et Ollama.
4.  **`egress_net`** : Sortie Internet contrôlée, **sans port publié**, réservée au crawl officiel, à l'envoi SMTP des OTP et au téléchargement des modèles/signatures.

La passerelle Nginx ne publie aucun chemin `/internal/*` : elle renvoie HTTP 403
pour `/internal/*`, `/api/internal/*` et `/api/v1/internal/*`. Ces routes sont
également protégées par l'en-tête `X-Internal-Token` et ne sont joignables que
depuis `backend_internal_net`.

### Commandes de Déploiement :
```bash
# 1. Copier et ajuster la configuration
cp .env.example .env

# 2. Construire les images Docker (sans override en production)
docker compose -f docker-compose.yml build

# 3. Démarrer tous les services en arrière-plan
docker compose -f docker-compose.yml up -d

# 4. Initialiser la base de données (Tables et Seed)
docker compose -f docker-compose.yml exec core-backend python -m app.db.seed

# 5. Télécharger le modèle Qwen dans le conteneur Ollama
docker compose -f docker-compose.yml exec ollama ollama pull qwen2.5:7b-instruct

# 6. Vérifier l'état des conteneurs
docker compose -f docker-compose.yml ps
```

> En production, utiliser exclusivement `-f docker-compose.yml` : le fichier
> `docker-compose.override.yml` (ports de développement) ne doit pas être chargé.

---

## 4. Déploiement Cloud-Native sur Kubernetes

L'ensemble des manifestes Kubernetes prêts pour la production se trouve dans `deploy/kubernetes/`.

### 1. Structure des Ressources K8s :
*   `namespace.yaml` : Namespace dédié `smartcampus`.
*   `configmap.yaml` : configuration non secrète. Les secrets ne sont **pas** versionnés : `secret.example.yaml` est un modèle, et `smartcampus-secrets` doit être créé dans le cluster avant `make k8s-apply` (le Makefile échoue explicitement sinon).
*   `network-policies.yaml` : Politiques réseau strictes interdisant tout trafic non explicitement autorisé (*Default Deny*).
*   `persistent-volumes.yaml` : PersistentVolumeClaims pour PostgreSQL (20Gi), MinIO (50Gi), Qdrant (20Gi) et Neo4j (15Gi).
*   `postgres-deployment.yaml`, `redis-deployment.yaml`, `minio-deployment.yaml`, `qdrant-deployment.yaml`, `neo4j-deployment.yaml`, `clamav-deployment.yaml`, `ollama-deployment.yaml`.
*   `frontend-deployment.yaml` : Déploiement de l'interface utilisateur web unifiée (2 réplicas) exposant le port 3000 ; `livenessProbe` et `readinessProbe` HTTP sur `/`.
*   `core-backend-deployment.yaml`, `ai-agent-deployment.yaml`, `rag-deployment.yaml` & `notification-deployment.yaml` : Déploiements applicatifs avec `livenessProbe` et `readinessProbe` (`/health/live` et `/health/ready`).
*   `ingestion-cronjob.yaml` : CronJob nocturne (02:00) de crawl poli des sites officiels, structuration avec preuve, upsert dans le core-backend puis indexation dans Qdrant/Neo4j.
*   `ingress.yaml` : Routage Ingress avec terminaison SSL/TLS et support WebSocket.
*   `hpa.yaml` : Autoscaling horizontal (2 à 8 réplicas) basé sur la charge CPU et RAM.

### 2. Déploiement en Une Commande via Kustomize :
```bash
kubectl apply -k deploy/kubernetes/
```

### 3. Vérification du Cluster :
```bash
# Vérifier les pods
kubectl get pods -n smartcampus -o wide

# Vérifier les services
kubectl get svc -n smartcampus

# Vérifier l'état de l'Ingress
kubectl get ingress -n smartcampus

# Vérifier les métriques HPA
kubectl get hpa -n smartcampus
```

---

## 5. Probes de Santé & Haute Disponibilité

Chaque microservice expose des sondes de santé normalisées consommées par Kubernetes et NGINX :
*   **Liveness Probe** : `GET /health/live` (Indique si le processus applicatif est actif).
*   **Readiness Probe** : `GET /health/ready` (Indique si les connexions aux bases de données, au cache Redis et aux modèles IA sont opérationnelles).

En cas de surcharge ou d'anomalie d'un pod, Kubernetes procède automatiquement à son redémarrage ou isole le trafic sans interruption de service (*Zero-Downtime Deployment*).
