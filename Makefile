# ==============================================================================
# SmartCampus AI — Commandes de développement et d'exploitation.
# Rôles: V / C / E / R (Responsable, pas d'Administrateur).
# ==============================================================================

.PHONY: help build up down restart logs status seed test verify ingest ingest-dry \
        ollama-pull frontend-dev k8s-apply k8s-delete health docs

help:
	@echo "SmartCampus AI — Commandes disponibles"
	@echo "  make build         Construire toutes les images Docker"
	@echo "  make up            Démarrer la pile (docker compose up -d)"
	@echo "  make down          Arrêter la pile (volumes conservés)"
	@echo "  make restart       Redémarrer les services"
	@echo "  make logs          Suivre tous les logs"
	@echo "  make status        État et healthchecks des conteneurs"
	@echo "  make health        Vérifier /health/ready de chaque API"
	@echo "  make seed          Créer le Responsable initial (les données viennent de make ingest)"
	@echo "  make ollama-pull   Télécharger qwen2.5:7b-instruct dans Ollama"
	@echo "  make ingest        Crawl + structuration + indexation (VRAIS documents)"
	@echo "  make ingest-dry    Pipeline local sans écrire en base (JSONL)"
	@echo "  make frontend-dev  Frontend Next.js en mode dev (http://localhost:3000)"
	@echo "  make test          Tests unitaires des 5 services Python"
	@echo "  make verify        tests + build + health (validation complète)"
	@echo "  make docs          Régénérer la documentation (docs/)"
	@echo "  make k8s-apply     Déployer via Kustomize"
	@echo "  make k8s-delete    Supprimer le déploiement Kubernetes"

build:
	docker compose build

up:
	docker compose up -d

down:
	docker compose down

restart:
	docker compose restart

logs:
	docker compose logs -f

status:
	docker compose ps

health:
	@for paire in core-backend:8000 ai-agent-service:8001 rag-service:8002 notification-service:8003; do \
	  service=$${paire%%:*}; port=$${paire##*:}; \
	  printf "%s: " $$service; \
	  docker compose exec -T $$service python -c "import sys,urllib.request;print(urllib.request.urlopen('http://localhost:'+sys.argv[1]+'/health/ready',timeout=5).status)" $$port 2>/dev/null || echo "unavailable"; \
	done

seed:
	docker compose exec core-backend python -m app.db.seed

ollama-pull:
	docker compose run --rm ollama-init

ingest:
	docker compose run --rm -e DRY_RUN=false -e SKIP_CRAWL=false ingestion-worker

ingest-dry:
	docker compose run --rm -e DRY_RUN=true ingestion-worker

frontend-dev:
	npm --prefix services/frontend run dev

test:
	docker compose run --rm -e TESTING=1 core-backend pytest -q tests/
	docker compose run --rm ai-agent-service pytest -q tests/
	docker compose run --rm rag-service pytest -q tests/
	docker compose run --rm notification-service pytest -q tests/
	docker compose run --rm ingestion-worker pytest -q tests/

verify: build test up health

docs:
	python scripts/generate_docs.py

k8s-apply:
	@kubectl -n smartcampus get secret smartcampus-secrets >/dev/null 2>&1 || { \
		echo "ERREUR: le secret smartcampus-secrets n'existe pas."; \
		echo "Créez-le depuis un fichier d'environnement réel (voir deploy/kubernetes/secret.example.yaml) :"; \
		echo "  kubectl -n smartcampus create secret generic smartcampus-secrets --from-env-file=.env.production"; \
		exit 1; \
	}
	kubectl apply -k deploy/kubernetes/

k8s-delete:
	kubectl delete -k deploy/kubernetes/
