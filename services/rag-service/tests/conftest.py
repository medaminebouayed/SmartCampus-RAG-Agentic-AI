"""
Configuration commune des tests unitaires hors ligne.

Le service n'est pas installé sous forme de paquet : on ajoute la racine
`services/rag-service` au `sys.path` pour pouvoir écrire `from app... import`.
Aucun service externe (Qdrant, Neo4j, Ollama) n'est démarré : toutes les
dépendances lourdes sont importées paresseusement par le code de production.
"""

from __future__ import annotations

import sys
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parents[1]
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))
