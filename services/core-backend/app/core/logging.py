"""Journalisation structurée (JSON) avec corrélation ``request_id``.

Chaque ligne de log est un objet JSON exploitables par un agrégateur (ELK,
Loki...). Le contexte de requête est stocké dans un ``ContextVar`` afin que
les journaux émis par les services possèdent toujours l'identifiant de corrélation.
"""

import json
import logging
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from app.core.config import settings

contexte_requete: ContextVar[Dict[str, Any]] = ContextVar("contexte_requete", default={})


class FormateurJSON(logging.Formatter):
    """Convertit les enregistrements Python en lignes JSON stables."""

    def format(self, record: logging.LogRecord) -> str:
        ctx = contexte_requete.get()
        document: Dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "service": "core-backend",
        }
        document.update(ctx)
        if record.exc_info:
            document["exception"] = self.formatException(record.exc_info)
        for cle, valeur in getattr(record, "extra_fields", {}).items():
            document[cle] = valeur
        return json.dumps(document, ensure_ascii=False, default=str)


def configurer_logging() -> None:
    """Installe le formateur JSON sur le logger racine une seule fois."""
    racine = logging.getLogger()
    if getattr(racine, "_smartcampus_json_ready", False):
        return
    for gestionnaire in list(racine.handlers):
        racine.removeHandler(gestionnaire)
    gestionnaire = logging.StreamHandler()
    gestionnaire.setFormatter(FormateurJSON())
    racine.addHandler(gestionnaire)
    racine.setLevel(getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO))
    racine._smartcampus_json_ready = True  # type: ignore[attr-defined]


def lier_contexte(request_id: str, method: str, path: str, client_ip: Optional[str] = None) -> None:
    """Attache le contexte de la requête courante aux journaux."""
    contexte_requete.set({
        "request_id": request_id,
        "method": method,
        "path": path,
        "client_ip": client_ip or "inconnu",
    })


def journaliser(
    level: int,
    message: str,
    logger_nom: str = "smartcampus.core",
    **champs: Any,
) -> None:
    """Écrit un log structuré en ajoutant des champs métier arbitraires."""
    logger = logging.getLogger(logger_nom)
    logger.log(level, message, extra={"extra_fields": champs})
