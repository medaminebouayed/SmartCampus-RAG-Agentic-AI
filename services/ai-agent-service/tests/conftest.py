"""Configuration commune des tests ai-agent-service (100 % hors ligne).

Les tests ne doivent jamais contacter Ollama, le core-backend ou le RAG.
Le LLM local reste activé en production via ``LLM_ENABLED=true`` dans .env,
mais il est désactivé par défaut ici ; les tests qui vérifient le chemin LLM
le réactivent explicitement avec un client simulé.
"""

from __future__ import annotations

import os

os.environ.setdefault("LLM_ENABLED", "false")
os.environ.setdefault("INTERNAL_SERVICE_TOKEN", "test-internal-token")
os.environ.setdefault("APP_ENV", "testing")
