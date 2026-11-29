# Manifeste des fichiers — SmartCampus AI

> Généré automatiquement par `scripts/generate_docs.py` (`make docs`).
> Chaque fichier du dépôt figure ci-dessous avec son rôle et sa taille.

| Fichier | Lignes | Rôle |
|---|---:|---|
| `.env` | 137 | Configuration active locale (secrets de développement). |
| `.env.example` | 131 | Template de configuration (placeholders uniquement). |
| `.freebuff/.gitignore` | 3 | Fichier de configuration ou données du projet. |
| `.freebuff/project-id` | 1 | Fichier de configuration ou données du projet. |
| `.github/workflows/ci.yml` | 62 | Manifests Docker/Kubernetes : commentaires inline en français. |
| `API_DOCUMENTATION.md` | 135 | Documentation complémentaire du service ou du dossier. |
| `deploy/kubernetes/ai-agent-deployment.yaml` | 88 | Manifests Kustomize : services, réseau, PVC, HPA, CronJob, Ingress. |
| `deploy/kubernetes/clamav-deployment.yaml` | 56 | Manifests Kustomize : services, réseau, PVC, HPA, CronJob, Ingress. |
| `deploy/kubernetes/configmap.yaml` | 62 | Manifests Kustomize : services, réseau, PVC, HPA, CronJob, Ingress. |
| `deploy/kubernetes/core-backend-deployment.yaml` | 61 | Manifests Kustomize : services, réseau, PVC, HPA, CronJob, Ingress. |
| `deploy/kubernetes/frontend-deployment.yaml` | 52 | Manifests Kustomize : services, réseau, PVC, HPA, CronJob, Ingress. |
| `deploy/kubernetes/hpa.yaml` | 58 | Manifests Kustomize : services, réseau, PVC, HPA, CronJob, Ingress. |
| `deploy/kubernetes/ingestion-cronjob.yaml` | 41 | Manifests Kustomize : services, réseau, PVC, HPA, CronJob, Ingress. |
| `deploy/kubernetes/ingress.yaml` | 54 | Manifests Kustomize : services, réseau, PVC, HPA, CronJob, Ingress. |
| `deploy/kubernetes/kustomization.yaml` | 28 | Manifests Kustomize : services, réseau, PVC, HPA, CronJob, Ingress. |
| `deploy/kubernetes/minio-deployment.yaml` | 83 | Manifests Kustomize : services, réseau, PVC, HPA, CronJob, Ingress. |
| `deploy/kubernetes/namespace.yaml` | 7 | Manifests Kustomize : services, réseau, PVC, HPA, CronJob, Ingress. |
| `deploy/kubernetes/neo4j-deployment.yaml` | 62 | Manifests Kustomize : services, réseau, PVC, HPA, CronJob, Ingress. |
| `deploy/kubernetes/network-policies.yaml` | 223 | Manifests Kustomize : services, réseau, PVC, HPA, CronJob, Ingress. |
| `deploy/kubernetes/notification-deployment.yaml` | 52 | Manifests Kustomize : services, réseau, PVC, HPA, CronJob, Ingress. |
| `deploy/kubernetes/ollama-deployment.yaml` | 61 | Manifests Kustomize : services, réseau, PVC, HPA, CronJob, Ingress. |
| `deploy/kubernetes/persistent-volumes.yaml` | 73 | Manifests Kustomize : services, réseau, PVC, HPA, CronJob, Ingress. |
| `deploy/kubernetes/postgres-deployment.yaml` | 55 | Manifests Kustomize : services, réseau, PVC, HPA, CronJob, Ingress. |
| `deploy/kubernetes/qdrant-deployment.yaml` | 48 | Manifests Kustomize : services, réseau, PVC, HPA, CronJob, Ingress. |
| `deploy/kubernetes/rag-deployment.yaml` | 74 | Manifests Kustomize : services, réseau, PVC, HPA, CronJob, Ingress. |
| `deploy/kubernetes/redis-deployment.yaml` | 47 | Manifests Kustomize : services, réseau, PVC, HPA, CronJob, Ingress. |
| `deploy/kubernetes/secret.example.yaml` | 32 | Modèle de Secret (placeholders), exclu de Kustomize ; secret réel créé hors dépôt. |
| `deploy/nginx/conf.d/default.conf` | 106 | Routes publiques : /, /api, /ws/chat, blocage /internal. |
| `deploy/nginx/nginx.conf` | 44 | Config Nginx : logs JSON, zones de rate limiting, gzip. |
| `DEPLOYMENT.md` | 149 | Documentation complémentaire du service ou du dossier. |
| `docker-compose.override.yml` | 76 | Overrides de développement : exposition des ports. |
| `docker-compose.yml` | 588 | Topologie production : 6 services applicatifs + 6 infra. |
| `docs/API.md` | 236 | Catalogue des routes, rôles, DTO et codes d'erreur. |
| `docs/ARCHITECTURE.md` | 102 | Services, réseaux, flux document → tables, ADR. |
| `docs/CONTRACTS.md` | 202 | Source de vérité des formats inter-services (V/C/E/R). |
| `docs/DATA_SOURCES.md` | 17 | Inventaire généré des sources officielles ingérées. |
| `docs/DEPLOYMENT.md` | 157 | Docker, Kubernetes, TLS, sauvegardes, secrets. |
| `docs/EVALUATION.md` | 93 | Protocole et métriques du benchmark (ablation incluse). |
| `docs/LEARNING_GUIDE.md` | 72 | Parcours d'apprentissage et concepts par dossier. |
| `docs/RAG_ARCHITECTURE.md` | 103 | Ensemble RAG : dense, BM25, graphe, SQL, CRAG, Self-RAG. |
| `docs/RUNBOOK.md` | 91 | Exploitation, incidents et démo de soutenance. |
| `docx_full_text.txt` | 388 | Extraction texte du DOCX API/RBAC (référence des contrats). |
| `Makefile` | 91 | Commandes : build, up, ingest, test, verify, k8s. |
| `ml-fine-tuning/data/train.jsonl` | 15 | Matériel optionnel : NON utilisé dans cette version (pas de fine-tuning). |
| `ml-fine-tuning/data/val.jsonl` | 3 | Matériel optionnel : NON utilisé dans cette version (pas de fine-tuning). |
| `ml-fine-tuning/dataset_prep/format_chatml.py` | 59 | Matériel optionnel : NON utilisé dans cette version (pas de fine-tuning). |
| `ml-fine-tuning/dataset_prep/generate_synthetic_data.py` | 118 | Matériel optionnel : NON utilisé dans cette version (pas de fine-tuning). |
| `ml-fine-tuning/dataset_prep/raw_dataset.json` | 110 | Matériel optionnel : NON utilisé dans cette version (pas de fine-tuning). |
| `ml-fine-tuning/evaluate/evaluate_bleu_rouge.py` | 58 | Matériel optionnel : NON utilisé dans cette version (pas de fine-tuning). |
| `ml-fine-tuning/evaluate/evaluate_intent_accuracy.py` | 48 | Matériel optionnel : NON utilisé dans cette version (pas de fine-tuning). |
| `ml-fine-tuning/export/export_to_ollama.py` | 37 | Matériel optionnel : NON utilisé dans cette version (pas de fine-tuning). |
| `ml-fine-tuning/export/merge_lora.py` | 36 | Matériel optionnel : NON utilisé dans cette version (pas de fine-tuning). |
| `ml-fine-tuning/README.md` | 75 | Matériel optionnel : NON utilisé dans cette version (pas de fine-tuning). |
| `ml-fine-tuning/requirements.txt` | 12 | Matériel optionnel : NON utilisé dans cette version (pas de fine-tuning). |
| `ml-fine-tuning/train/config.yaml` | 38 | Matériel optionnel : NON utilisé dans cette version (pas de fine-tuning). |
| `ml-fine-tuning/train/train_peft_hf.py` | 98 | Matériel optionnel : NON utilisé dans cette version (pas de fine-tuning). |
| `ml-fine-tuning/train/train_unsloth.py` | 85 | Matériel optionnel : NON utilisé dans cette version (pas de fine-tuning). |
| `Modelfile` | 19 | Fichier de configuration ou données du projet. |
| `pdf_full_text.txt` | 333 | Extraction texte de l'énoncé PDF (référence des exigences). |
| `Projet_IAG_p3_26_27.pdf` | 34853 | Document source officiel fourni avec le projet. |
| `RAG_ARCHITECTURE.md` | 97 | Documentation complémentaire du service ou du dossier. |
| `README.md` | 131 | Point d'entrée : vision, acteurs, démarrage, liens vers la doc. |
| `scripts/evaluate_rag.py` | 157 | Benchmark reproductible du RAG sur un golden set. |
| `scripts/generate_docs.py` | 229 | Générateur de ce manifeste et de l'inventaire des sources. |
| `scripts/smoke.py` | 90 | Test de fumée : health de tous les services + contrat RAG. |
| `services/ai-agent-service/app/__init__.py` | 1 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/app/audio/__init__.py` | 1 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/app/audio/init_model.py` | 25 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/app/audio/whisper_stt.py` | 254 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/app/core/__init__.py` | 1 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/app/core/config.py` | 102 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/app/graph/__init__.py` | 1 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/app/graph/agents.py` | 673 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/app/graph/state.py` | 164 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/app/graph/workflow.py` | 250 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/app/llm/__init__.py` | 5 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/app/llm/ollama_client.py` | 92 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/app/main.py` | 499 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/app/nlp/__init__.py` | 1 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/app/nlp/dialect_detector.py` | 270 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/app/nlp/prompts.py` | 231 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/app/rag/__init__.py` | 1 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/app/rag/client.py` | 154 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/app/rag/merged_rag_pipeline.py` | 64 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/Dockerfile` | 57 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/README.md` | 72 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/requirements.txt` | 15 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/tests/__init__.py` | 1 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/tests/conftest.py` | 15 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/tests/test_llm.py` | 59 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/tests/test_rag_and_agents.py` | 210 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/ai-agent-service/tests/test_workflow.py` | 78 | Superviseur LangGraph : dialectes, voix, streaming, outils. |
| `services/core-backend/app/api/deps.py` | 173 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/api/v1/admin.py` | 89 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/api/v1/appointments.py` | 307 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/api/v1/auth.py` | 305 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/api/v1/candidates.py` | 244 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/api/v1/conversations.py` | 273 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/api/v1/documents.py` | 261 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/api/v1/emails.py` | 66 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/api/v1/formations.py` | 96 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/api/v1/internal.py` | 260 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/api/v1/notifications.py` | 59 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/api/v1/preinscriptions.py` | 210 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/api/v1/qcm.py` | 474 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/api/v1/recommendations.py` | 129 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/api/v1/router.py` | 41 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/api/v1/stats.py` | 202 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/core/audit.py` | 57 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/core/casbin_enforcer.py` | 50 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/core/config.py` | 261 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/core/crypto.py` | 62 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/core/exceptions.py` | 372 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/core/http_client.py` | 114 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/core/logging.py` | 71 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/core/pagination.py` | 111 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/core/rate_limit.py` | 124 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/core/rbac_model.conf` | 19 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/core/rbac_policy.csv` | 54 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/core/security.py` | 137 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/db/base.py` | 69 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/db/models.py` | 910 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/db/seed.py` | 126 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/main.py` | 272 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/schemas/__init__.py` | 6 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/schemas/appointment.py` | 14 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/schemas/appointments.py` | 74 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/schemas/auth.py` | 186 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/schemas/candidate.py` | 18 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/schemas/candidates.py` | 226 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/schemas/conversation.py` | 14 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/schemas/conversations.py` | 126 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/schemas/document.py` | 5 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/schemas/documents.py` | 97 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/schemas/internal.py` | 143 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/schemas/notification.py` | 21 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/schemas/notifications.py` | 50 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/schemas/qcm.py` | 77 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/schemas/recommendation.py` | 11 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/schemas/recommendations.py` | 47 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/schemas/stats.py` | 84 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/services/__init__.py` | 7 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/services/agent_tools.py` | 717 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/services/auth_service.py` | 346 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/services/candidate_service.py` | 148 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/services/ingestion.py` | 584 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/services/qcm_service.py` | 36 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/services/rgpd.py` | 188 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/services/security_scan.py` | 147 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/app/services/storage.py` | 93 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/Dockerfile` | 64 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/requirements.txt` | 28 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/tests/conftest.py` | 64 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/tests/test_api.py` | 27 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/tests/test_formations_fixture.py` | 35 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/core-backend/tests/test_internal_validate_actor.py` | 178 | API métier FastAPI : auth, RBAC Casbin, SQL, RGPD, MinIO. |
| `services/data-pipeline/crawler/__init__.py` | 9 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/crawler/spider.py` | 792 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/Dockerfile` | 63 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/extractors/__init__.py` | 46 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/extractors/docx_extractor.py` | 128 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/extractors/html_extractor.py` | 95 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/extractors/pdf_extractor.py` | 99 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/extractors/text_extractor.py` | 172 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/pipeline_runner.py` | 465 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/preprocessor/__init__.py` | 6 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/preprocessor/chunker.py` | 161 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/preprocessor/text_cleaner.py` | 71 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/publisher.py` | 283 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/README.md` | 121 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/requirements.txt` | 19 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/structurer/__init__.py` | 27 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/structurer/fallback.py` | 198 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/structurer/graph.py` | 88 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/structurer/grounding.py` | 272 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/structurer/llm.py` | 143 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/structurer/models.py` | 207 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/structurer/structurer.py` | 105 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/tests/__init__.py` | 6 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/tests/test_chunker.py` | 46 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/tests/test_dedup.py` | 39 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/tests/test_entities.py` | 166 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/tests/test_media_exclusion.py` | 44 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/tests/test_pipeline.py` | 94 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/tests/test_publisher_dry_run.py` | 79 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/data-pipeline/tests/test_url_filtering.py` | 50 | Crawler poli, extraction, chunking, structuration, publication. |
| `services/frontend/.dockerignore` | 18 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/app/candidat/page.tsx` | 436 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/app/connexion/page.tsx` | 202 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/app/enseignant/page.tsx` | 280 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/app/error.tsx` | 32 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/app/layout.tsx` | 44 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/app/loading.tsx` | 25 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/app/not-found.tsx` | 20 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/app/page.tsx` | 240 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/app/responsable/page.tsx` | 324 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/components/AssistantChat.tsx` | 519 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/components/AuthProvider.tsx` | 141 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/components/BoutonAssistant.tsx` | 23 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/components/CoquilleTableau.tsx` | 155 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/components/Decors.tsx` | 73 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/components/Entete.tsx` | 123 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/components/Etats.tsx` | 125 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/components/Logo.tsx` | 35 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/components/Pied.tsx` | 88 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/Dockerfile` | 48 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/lib/api.ts` | 816 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/lib/types.ts` | 603 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/next-env.d.ts` | 6 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/next.config.ts` | 28 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/package-lock.json` | 966 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/package.json` | 26 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/public/robots.txt` | 4 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/README.md` | 115 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/styles/globals.css` | 618 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/tsconfig.json` | 26 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/frontend/tsconfig.tsbuildinfo` | 1 | Application Next.js 15 / React 19 / TypeScript (design 2i2s). |
| `services/notification-service/.dockerignore` | 15 | Emails/OTP/relances multilingues, idempotence Redis. |
| `services/notification-service/app/__init__.py` | 8 | Emails/OTP/relances multilingues, idempotence Redis. |
| `services/notification-service/app/core/__init__.py` | 5 | Emails/OTP/relances multilingues, idempotence Redis. |
| `services/notification-service/app/core/config.py` | 186 | Emails/OTP/relances multilingues, idempotence Redis. |
| `services/notification-service/app/core/errors.py` | 120 | Emails/OTP/relances multilingues, idempotence Redis. |
| `services/notification-service/app/core/metrics.py` | 75 | Emails/OTP/relances multilingues, idempotence Redis. |
| `services/notification-service/app/core/security.py` | 88 | Emails/OTP/relances multilingues, idempotence Redis. |
| `services/notification-service/app/main.py` | 394 | Emails/OTP/relances multilingues, idempotence Redis. |
| `services/notification-service/app/service.py` | 737 | Emails/OTP/relances multilingues, idempotence Redis. |
| `services/notification-service/app/templates/__init__.py` | 123 | Emails/OTP/relances multilingues, idempotence Redis. |
| `services/notification-service/app/templates/arabizi.py` | 154 | Emails/OTP/relances multilingues, idempotence Redis. |
| `services/notification-service/app/templates/base.py` | 89 | Emails/OTP/relances multilingues, idempotence Redis. |
| `services/notification-service/app/templates/derja.py` | 154 | Emails/OTP/relances multilingues, idempotence Redis. |
| `services/notification-service/app/templates/fr.py` | 157 | Emails/OTP/relances multilingues, idempotence Redis. |
| `services/notification-service/Dockerfile` | 60 | Emails/OTP/relances multilingues, idempotence Redis. |
| `services/notification-service/pytest.ini` | 8 | Emails/OTP/relances multilingues, idempotence Redis. |
| `services/notification-service/README.md` | 188 | Emails/OTP/relances multilingues, idempotence Redis. |
| `services/notification-service/requirements.txt` | 29 | Emails/OTP/relances multilingues, idempotence Redis. |
| `services/notification-service/tests/__init__.py` | 5 | Emails/OTP/relances multilingues, idempotence Redis. |
| `services/notification-service/tests/conftest.py` | 156 | Emails/OTP/relances multilingues, idempotence Redis. |
| `services/notification-service/tests/test_api.py` | 154 | Emails/OTP/relances multilingues, idempotence Redis. |
| `services/notification-service/tests/test_service.py` | 252 | Emails/OTP/relances multilingues, idempotence Redis. |
| `services/notification-service/tests/test_templates.py` | 125 | Emails/OTP/relances multilingues, idempotence Redis. |
| `services/rag-service/.dockerignore` | 9 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/app/__init__.py` | 16 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/app/core/__init__.py` | 7 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/app/core/config.py` | 245 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/app/core/context.py` | 32 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/app/core/errors.py` | 91 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/app/core/metrics.py` | 122 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/app/core/middleware.py` | 63 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/app/core/schemas.py` | 252 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/app/init_models.py` | 25 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/app/main.py` | 312 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/app/rag/__init__.py` | 22 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/app/rag/crag.py` | 288 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/app/rag/embeddings.py` | 172 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/app/rag/fusion.py` | 147 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/app/rag/generator.py` | 241 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/app/rag/graph_rag.py` | 505 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/app/rag/multi_query.py` | 250 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/app/rag/pipeline.py` | 773 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/app/rag/rerank.py` | 153 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/app/rag/router.py` | 199 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/app/rag/self_rag.py` | 210 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/app/rag/sparse.py` | 224 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/app/rag/sql_facts.py` | 182 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/app/rag/vector_store.py` | 416 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/Dockerfile` | 50 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/README.md` | 151 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/requirements.txt` | 28 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/tests/conftest.py` | 17 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/tests/test_chunks.py` | 104 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/tests/test_crag.py` | 100 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/tests/test_fusion.py` | 89 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/tests/test_pipeline_smoke.py` | 207 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `services/rag-service/tests/test_router.py` | 65 | RAG avancé : Qdrant, BM25, reranker, Neo4j, CRAG, Self-RAG. |
| `SmartCampus-AI-Conception-des-API-et-règles-daccès.docx` | 484 | Document source officiel fourni avec le projet. |
| `SmartCampus-ClassDiagram.jpg` | 1580 | Diagramme de classes : 3 acteurs + visiteur. |
| `SmartCampus.drawio` | 990 | Source éditable du diagramme de classes. |
| `tests/contract/test_contracts.py` | 82 | Tests de contrat et de fumée inter-services. |
| `tests/evaluation/golden_questions.jsonl` | 60 | Tests de contrat et de fumée inter-services. |
| `tests/README.md` | 13 | Tests de contrat et de fumée inter-services. |

**Total : 280 fichiers, 76669 lignes.**

Les fichiers générés (`.next`, `node_modules`, `__pycache__`, `venv`, `dist`) sont exclus volontairement.
