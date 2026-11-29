# ============================================================
# Image production du microservice de notifications SmartCampus
# ============================================================
# Construction en deux étapes :
#   1. builder : crée un environnement virtuel isolé dans /opt/venv ;
#   2. runtime : ne copie que ce venv + le code source, et exécute
#      l'application avec un utilisateur NON ROOT (appuser, uid 1001).
# Aucun secret n'est intégré à l'image : tout vient de l'environnement.

# --- Étape 1 : compilation / installation des dépendances ---
FROM python:3.11-slim AS builder

WORKDIR /app

# Outils de build nécessaires à certaines roues uvicorn[standard].
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# venv hors de /root : il sera lisible par appuser à l'exécution.
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# --- Étape 2 : image d'exécution, minimale ---
FROM python:3.11-slim

WORKDIR /app

# curl sert uniquement au HEALTHCHECK docker (aucun autre outil système).
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Le code applicatif est copié avec les droits appuser dès la copie.
COPY --chown=1001:1001 . /app/

# Utilisateur dédié, sans shell privilégié : principe du moindre privilège.
RUN groupadd -g 1001 appgroup && \
    useradd -u 1001 -g appgroup -s /bin/sh -m appuser && \
    chown -R appuser:appgroup /app

USER appuser

# Port interne défini dans docs/CONTRACTS.md §1.
EXPOSE 8003

# Sonde Docker : le liveness ne touche aucun service externe.
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD curl -f http://localhost:8003/health/live || exit 1

# uvicorn est résolu depuis /opt/venv/bin grâce au PATH ci-dessus.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8003"]
