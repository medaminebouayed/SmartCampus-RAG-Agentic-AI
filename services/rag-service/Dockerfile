# ==============================================================================
# Image Docker du microservice rag-service (port interne 8002)
# ==============================================================================
# Python 3.12 : compatible avec pydantic-settings, sentence-transformers et
# le driver neo4j épinglés dans requirements.txt.
FROM python:3.12-slim

# Variables d'environnement Python : pas d'écriture de bytecode, logs non bufferisés,
# pas de cache pip dans l'image finale.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# curl est uniquement utilisé par le HEALTHCHECK local (`/health/live`, qui ne
# dépend d'aucun service externe). build-essential permet de compiler les
# dépendances natives de sentence-transformers si aucun wheel n'est disponible.
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl build-essential \
    && rm -rf /var/lib/apt/lists/*

# Installation des dépendances avant copie du code : meilleur cache Docker.
# torch est volontairement la variante CUDA (dépendances NVIDIA incluses) :
# les embeddings bge-m3 et le reranker bge-reranker-v2-m3 tournent sur GPU.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Utilisateur non-root : le conteneur n'écrit que dans /app (aucun fichier
# système), conformément aux bonnes pratiques de sécurité.
RUN useradd --create-home --uid 10001 --shell /bin/bash appuser \
    && mkdir -p /home/appuser/.cache/huggingface \
    && chown -R appuser:appuser /app /home/appuser/.cache
COPY --chown=appuser:appuser app ./app
COPY --chown=appuser:appuser README.md ./README.md

USER appuser

EXPOSE 8002

# Le healthcheck interroge /health/live : aucune dépendance externe, donc il
# ne peut pas provoquer de redémarrage en cascade si Qdrant est momentanément
# indisponible (la disponibilité réelle est vérifiée par /health/ready).
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8002/health/live || exit 1

# Un seul worker : les modèles sentence-transformers sont chargés une fois par
# processus (singletons paresseux) afin de ne pas multiplier la RAM.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8002", "--workers", "1"]
