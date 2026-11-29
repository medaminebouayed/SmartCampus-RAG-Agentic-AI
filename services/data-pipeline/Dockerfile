# ============================================================================
# Image multi-stage du worker d'ingestion SmartCampus.
#
# Le stage `builder` compile/installe les dépendances dans un venv isolé.
# Le stage `runtime` ne contient que ce venv, le code source et les binaires
# système nécessaires (libmagic pour le MIME réel, antiword pour les .doc).
# L'utilisateur applicatif n'est PAS root.
# ============================================================================

FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        libmagic1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY requirements.txt .
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --upgrade pip \
    && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt


# ----------------------------------------------------------------------------
# Image d'exécution
# ----------------------------------------------------------------------------
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONPATH="/app" \
    OUTPUT_DIR="/app/data/processed" \
    SCRAPE_DIR="/app/data/scraped"

# ca-certificates : indispensable car le crawleur exige la vérification TLS.
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates \
        libmagic1 \
        antiword \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 1001 appgroup \
    && useradd --uid 1001 --gid appgroup --create-home --shell /bin/sh appuser \
    && mkdir -p /app/data/scraped /app/data/processed \
    && chown -R appuser:appgroup /app

WORKDIR /app
COPY --from=builder --chown=appuser:appgroup /opt/venv /opt/venv
COPY --chown=appuser:appgroup . /app

USER appuser

# Le service est un job one-shot : pas de serveur HTTP à interroger.
# Le healthcheck valide simplement que le CLI et ses imports sont opérationnels,
# sans aucune dépendance externe (conforme au contrat §8 `/health/live` logique).
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD ["python", "pipeline_runner.py", "--healthcheck"]

ENTRYPOINT ["python", "pipeline_runner.py"]
CMD []
