# ============================================================
# Build Docker de production du core-backend SmartCampus.
# Le virtualenv du builder est copié dans le runtime afin que
# l'utilisateur non root « appuser » puisse exécuter uvicorn.
# ============================================================

# --- Étape 1 : compilation ---
FROM python:3.11-slim AS builder

WORKDIR /app

# Dépendances système nécessaires à la construction des paquets Python.
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libmagic1 \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Virtualenv isolé, hors de /root, pour être lisible par appuser.
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Installation des dépendances épinglées dans requirements.txt.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# --- Étape 2 : exécution ---
FROM python:3.11-slim

WORKDIR /app

# Uniquement les bibliothèques système nécessaires à l'exécution.
RUN apt-get update && apt-get install -y --no-install-recommends \
    libmagic1 \
    libpq5 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copie du virtualenv déjà construit (aucune installation en production).
COPY --from=builder /opt/venv /opt/venv

# Les binaires du venv sont prioritaires dans le PATH.
ENV PATH="/opt/venv/bin:$PATH"
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Code applicatif.
COPY . /app/

# Utilisateur non root : aucune écriture possible en tant que root.
RUN groupadd -g 1001 appgroup && \
    useradd -u 1001 -g appgroup -s /bin/sh -m appuser && \
    chown -R appuser:appgroup /app

USER appuser

EXPOSE 8000

# Sonde Docker : s'appuie sur /health/live (sans dépendance externe).
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD curl -f http://localhost:8000/health/live || exit 1

# uvicorn est présent dans /opt/venv/bin et exécutable par appuser.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
